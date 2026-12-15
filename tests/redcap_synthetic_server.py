"""Servidor local reproducible para comprobar REV RCP 2.0 y actualización con dobles."""

import argparse
import json
from pathlib import Path
from threading import Lock
from unittest.mock import patch

import uvicorn

from src.cu04.csv_export import SyntheticFormat
from src.cu04.orquestacion import RecorridoDigital
from src.cu04.redcap import CreationPolicy, Destination, RowContext, SyntheticRedcapAdapter, WriteRejected
from src.cu04.web import create_app
from src.cu04.web.redcap_config import SyntheticRedcapConfig
from test_cu04_revision import sources

DESTINATION = Destination("redcap-sintetico", "proyecto-ficticio")
EVENT = "basal_arm_1"
COLS = ("usos_material___2", "usos_material___6")
CONTEXTS = tuple(RowContext(f"SYN-{index:03}", EVENT) for index in range(1, 7))


def creation_policy(auto):
    return CreationPolicy("demo_identity", r"PERSON-[A-Z0-9]+", None if auto else r"NEW-[0-9]+",
                          EVENT, frozenset(COLS))


class RedcapTransport:
    def __init__(self):
        self.rows = {context.record: dict.fromkeys(COLS, "") for context in CONTEXTS}
        self.rows["SYN-002"] = dict(zip(COLS, ("1", "0")))
        for record in ("SYN-003", "SYN-004"):
            self.rows[record][COLS[0]] = "0"
        self.writes = []
        self.creation_auto = False
        self.creation_failure = None
        self.creation_refs = {}
        self.pending_identities = set()
        self.pending_ids = set()
        self.creations = []
        self.create_requests = 0
        self.before_create = None
        self.before_read = None
        self.after_write = None
        self.before_authorize = None
        self.allowed = True
        self.read_count = {}
        self.lock = Lock()

    def authorize(self, _actor, _context):
        if self.before_authorize:
            self.before_authorize()
        return self.allowed

    def _lookup_creation(self, form):
        identity, record = form["identity"], form.get("recordId")
        assert form["identityField"] == "demo_identity"
        with self.lock:
            return {
                "complete": identity not in self.pending_identities and record not in self.pending_ids,
                "idTaken": record in self.rows,
                "matches": [{"recordId": key, "reference": self.creation_refs.get(key)}
                            for key, row in self.rows.items() if row.get("demo_identity") == identity],
            }

    def _create(self, form):
        row, = json.loads(form["data"])
        policy = creation_policy(self.creation_auto)
        identity, record = row.get(policy.identity_field), row.get("demo_id")
        if self.before_create:
            self.before_create()
        with self.lock:
            self.create_requests += 1
            if (form["forceAutoNumber"] != str(policy.auto_number).lower()
                    or row.get("redcap_event_name") != policy.event
                    or not policy.required_columns <= row.keys()
                    or not identity or identity in self.pending_identities or record in self.pending_ids
                    or (record is not None if policy.auto_number else not record or not policy.valid_record(record))
                    or record in self.rows
                    or any(item.get(policy.identity_field) == identity for item in self.rows.values())):
                raise WriteRejected("write_rejected")
            if self.creation_failure == "timeout_before":
                self.pending_identities.add(identity)
                if record is not None:
                    self.pending_ids.add(record)
                raise TimeoutError("detalle-remoto-sintetico")
            if policy.auto_number:
                record = str(max((int(key) for key in self.rows if key.isascii() and key.isdecimal()), default=0) + 1)
            self.rows[record] = {key: value for key, value in row.items() if key not in ("demo_id", "redcap_event_name")}
            self.creation_refs[record] = form["reference"]
            self.creations.append((record, row.copy()))
        if self.creation_failure == "timeout_after":
            raise TimeoutError("detalle-remoto-sintetico")
        return {} if self.creation_failure == "unknown_id" else {"recordId": record}

    def __call__(self, destination, form):
        assert destination == DESTINATION
        match form["content"]:
            case "project":
                return {"project_id": destination.project, "is_longitudinal": 1, "record_id_field": "demo_id",
                        "synthetic_auto_number": self.creation_auto}
            case "metadata":
                return [
                    {"field_name": "demo_id", "form_name": "demo", "field_type": "text"},
                    {"field_name": "demo_identity", "form_name": "demo", "field_type": "text"},
                    {"field_name": "usos_material", "form_name": "demo", "field_type": "checkbox",
                     "select_choices_or_calculations": "2, Registro | 6, Revisión | 8, Archivo"},
                    {"field_name": "material_presente", "form_name": "demo", "field_type": "yesno"},
                ]
            case "formEventMapping":
                return [{"unique_event_name": EVENT, "form": "demo"}]
            case "repeatingFormsEvents":
                return []
            case "record":
                if form["action"] == "syntheticCreationLookup":
                    return self._lookup_creation(form)
                if form["action"] == "syntheticCreate":
                    return self._create(form)
                if form["action"] == "export":
                    record = form["records[0]"]
                    if self.before_read:
                        self.before_read()
                    with self.lock:
                        count = self.read_count.get(record, 0) + 1
                        self.read_count[record] = count
                        if record == "SYN-006" and count == 2:
                            self.rows[record][COLS[0]] = "0"
                        return [{"demo_id": record, "redcap_event_name": EVENT, **self.rows[record]}] if record in self.rows else []
                row, = json.loads(form["data"])
                record = row.pop("demo_id")
                event = row.pop("redcap_event_name")
                with self.lock:
                    if record not in self.rows or event != EVENT:
                        raise WriteRejected("write_rejected")
                    self.writes.append((record, row.copy()))
                    self.rows[record].update(row)
                if self.after_write:
                    self.after_write()
                if record == "SYN-005":
                    raise TimeoutError("detalle-remoto-sintetico")
                return {"count": 1}
        raise AssertionError("Operación de ensayo desconocida")


def config(transport, *, enable_creation=False):
    metadata = SyntheticRedcapAdapter(transport).read_metadata(DESTINATION)
    return SyntheticRedcapConfig(DESTINATION, metadata, "diccionario-sintetico", CONTEXTS, transport,
                                 ((CONTEXTS[3], frozenset({COLS[0]})),),
                                 transport.authorize,
                                 creation=creation_policy(transport.creation_auto) if enable_creation else None,
                                 authorize_creation=lambda actor, context, _identity: transport.authorize(actor, context))


def csv_format():
    return SyntheticFormat("proyecto-ficticio", ("actualizacion",), (("record", "demo_id"), ("event", "visita")),
                           (("material_presente", "material"),),
                           (("usos_material", "2", "uso_2"), ("usos_material", "6", "uso_6")))


def package():
    doc, clinical, prepared, settings, fields = sources()
    return RecorridoDigital({}, doc, clinical, prepared, fields, settings, settings,
                            tuple(item.campo_id for item in prepared.campos))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--v1", action="store_true")
    parser.add_argument("--creation", choices=("explicit", "auto"), default="explicit")
    parser.add_argument("--creation-failure", choices=("timeout_before", "timeout_after", "unknown_id"))
    parser.add_argument("--port", type=int, choices=(8000, 5173), default=8000)
    parser.add_argument("--clock-file", type=Path, help="Archivo del perfil de prueba con segundos de reloj simulados.")
    args = parser.parse_args()
    root = args.profile.resolve()
    injected = {"clock": lambda: float(args.clock_file.read_text())} if args.clock_file else {}
    transport = RedcapTransport()
    transport.creation_auto = args.creation == "auto"
    transport.creation_failure = args.creation_failure
    app = create_app(temp_root=root / "runs", settings_root=root / "settings",
                     redcap_config=config(transport, enable_creation=True), csv_format=csv_format(), **injected)
    options = dict(host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)
    if args.v1:
        uvicorn.run(app, **options)
    else:
        with patch("src.cu04.web.execution.ejecutar", return_value=package()):
            uvicorn.run(app, **options)
