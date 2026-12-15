import json
import unittest

from src.cu04 import incorporacion, redcap
from src.cu04.revision import AutomaticBase, Command
from test_cu04_revision import NOW, sources_with


DESTINATION = redcap.Destination("instancia-sintetica", "proyecto-ficticio")
CONTEXT = redcap.RowContext("SYN-001", "seguimiento_arm_1", "demo", 1)
COLUMNS = ("usos_material___2", "usos_material___6")


class SyntheticTransport:
    def __init__(self):
        self.forms = []
        self.rows = {
            ("SYN-001", "seguimiento_arm_1", "demo", "1"): dict.fromkeys(COLUMNS, ""),
            ("SYN-001", "seguimiento_arm_1", "demo", "2"): dict.fromkeys(COLUMNS, "1"),
        }
        self.failure = None

    def __call__(self, destination, form):
        self.forms.append((destination, form.copy()))
        if self.failure:
            raise self.failure
        match form["content"]:
            case "project":
                return {"project_id": destination.project, "is_longitudinal": 1, "record_id_field": "demo_id"}
            case "metadata":
                return [
                    {"field_name": "usos_material", "form_name": "demo", "field_type": "checkbox",
                     "select_choices_or_calculations": "8, Archivo | 6, Revisión | 2, Registro"},
                    {"field_name": "demo_id", "form_name": "demo", "field_type": "text"},
                    {"field_name": "fecha_hito", "form_name": "demo", "field_type": "text",
                     "text_validation_type_or_show_slider_number": "date_dmy"},
                ]
            case "formEventMapping":
                return [{"unique_event_name": "seguimiento_arm_1", "form": "demo"}]
            case "repeatingFormsEvents":
                return [{"event_name": "seguimiento_arm_1", "form_name": "demo"}]
            case "record":
                keys = ("demo_id", "redcap_event_name", "redcap_repeat_instrument", "redcap_repeat_instance")
                if form["action"] == "export":
                    return [{**dict(zip(keys, row)), **values} for row, values in self.rows.items()
                            if row[0] == form["records[0]"]]
                if form["action"] == "import":
                    row, = json.loads(form["data"])
                    key = tuple(str(row.pop(name)) for name in keys)
                    if key not in self.rows:
                        raise redcap.WriteRejected("ficticio-cuerpo-de-rechazo")
                    self.rows[key].update(row)
                    return {"count": 1}
        raise AssertionError("operacion-no-prevista")


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.transport = SyntheticTransport()
        self.client = redcap.SyntheticRedcapAdapter(self.transport)

    def test_scoped_read_and_exact_existing_row_payload(self):
        meta = self.client.read_metadata(DESTINATION)
        self.assertEqual(meta.fields[2].codes, ("2", "6", "8"))
        self.assertEqual(self.client.read_row(DESTINATION, meta, CONTEXT, COLUMNS), dict.fromkeys(COLUMNS, ""))
        _, read = self.transport.forms[-1]
        self.assertEqual(read["rawOrLabel"], "raw")
        self.assertEqual({value for key, value in read.items() if key.startswith("fields[")},
                         {"demo_id", "usos_material"})
        self.client.update_existing(DESTINATION, meta, CONTEXT, dict(zip(COLUMNS, ("1", "0"))))
        _, form = self.transport.forms[-1]
        self.assertEqual((form["forceAutoNumber"], form["overwriteBehavior"], form["dateFormat"]),
                         ("false", "normal", "YMD"))
        self.assertEqual(json.loads(form["data"]), [{
            "demo_id": "SYN-001", "redcap_event_name": "seguimiento_arm_1", "redcap_repeat_instrument": "demo",
            "redcap_repeat_instance": "1", "usos_material___2": "1", "usos_material___6": "0",
        }])
        self.assertEqual(self.transport.rows[("SYN-001", "seguimiento_arm_1", "demo", "2")],
                         dict.fromkeys(COLUMNS, "1"))

    def test_missing_row_is_unconfirmed_on_read_and_double_refuses_to_create(self):
        meta = self.client.read_metadata(DESTINATION)
        self.transport.rows.clear()
        with self.assertRaisesRegex(redcap.RemoteError, "^record_unconfirmed$"):
            self.client.read_row(DESTINATION, meta, CONTEXT, COLUMNS)
        with self.assertRaisesRegex(redcap.WriteRejected, "^write_rejected$"):
            self.client.update_existing(DESTINATION, meta, CONTEXT, {COLUMNS[0]: "1"})
        self.assertEqual(self.transport.rows, {})

    def test_ambiguous_context_rejected_and_unread_column_is_not_blank(self):
        def send(destination, form):
            response = self.transport(destination, form)
            if form["content"] != "record":
                return response
            if len(self.transport.rows) == 2:
                return response + response[:1]
            return response
        client = redcap.SyntheticRedcapAdapter(send)
        meta = client.read_metadata(DESTINATION)
        with self.assertRaisesRegex(redcap.RemoteError, "^ambiguous_record$"):
            client.read_row(DESTINATION, meta, CONTEXT, COLUMNS)
        del self.transport.rows[("SYN-001", "seguimiento_arm_1", "demo", "2")]
        del self.transport.rows[("SYN-001", "seguimiento_arm_1", "demo", "1")][COLUMNS[1]]
        self.assertEqual(client.read_row(DESTINATION, meta, CONTEXT, COLUMNS), {COLUMNS[0]: ""})

    def test_invalid_operation_cannot_send_identity_or_empty_to_overwrite(self):
        meta = self.client.read_metadata(DESTINATION)
        form_count = len(self.transport.forms)
        for changes in ({"demo_id": "SYN-002"}, {COLUMNS[0]: ""}, {"origins": "cita-ficticia"}):
            with self.subTest(changes=changes):
                with self.assertRaises(redcap.WriteRejected):
                    self.client.update_existing(DESTINATION, meta, CONTEXT, changes)
        self.assertEqual(len(self.transport.forms), form_count)

    def test_transport_failure_has_only_safe_error_and_never_retries(self):
        meta = self.client.read_metadata(DESTINATION)
        self.transport.failure = TimeoutError("token-ficticio-y-cuerpo")
        previous = len(self.transport.forms)
        with self.assertRaisesRegex(redcap.RemoteError, "^write_unconfirmed$") as caught:
            self.client.update_existing(DESTINATION, meta, CONTEXT, {COLUMNS[0]: "1"})
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(len(self.transport.forms), previous + 1)
        self.transport.failure = PermissionError("token-ficticio-revocado")
        with self.assertRaisesRegex(redcap.RemoteError, "^remote_access_denied$"):
            self.client.read_metadata(DESTINATION)

    def test_real_revision_to_transport_and_verification(self):
        def configure(config, _clinical):
            config["fields"][2]["rule_ref"] = "regla/sintetica"
            config["fields"][2]["incorporation"] = {"rule_ref": "inc/fecha", "additional_rule": "no_aplica"}
        base = AutomaticBase(*sources_with(configure))
        review = base.initial("run-sintetico")
        for command in (Command("usos_material", 0, "accept"),
                        Command("fecha_hito", 1, "correct", {"kind": "date_dmy", "value": "4/5/2024"})):
            review = base.apply(review, command, actor="revisor-sintetico", now=NOW).review
        metadata = self.client.read_metadata(DESTINATION)
        row = self.transport.rows[("SYN-001", "seguimiento_arm_1", "demo", "1")]
        row["fecha_hito"] = ""
        row["usos_material___8"] = "1"
        session = incorporacion.UpdateSession(self.client)
        session.publish(incorporacion.UpdateSource(
            review.execution_id, "revisor-sintetico", base.snapshot_json(review), base.configuration,
            DESTINATION, CONTEXT, True, True, metadata, base.configuration_ref,
        ))
        operation = session.prepare()
        result = session.confirm(operation.id, operation.version)
        self.assertEqual(result.preview.state, "verificada")
        self.assertEqual(row, {"fecha_hito": "2024-05-04", "usos_material___2": "1",
                               "usos_material___6": "0", "usos_material___8": "1"})
        imports = [form for _, form in self.transport.forms if form.get("action") == "import"]
        sent, = json.loads(imports[0]["data"])
        self.assertEqual(sent, {
            "demo_id": "SYN-001", "redcap_event_name": "seguimiento_arm_1", "redcap_repeat_instrument": "demo",
            "redcap_repeat_instance": "1", "fecha_hito": "2024-05-04",
            "usos_material___2": "1", "usos_material___6": "0",
        })
        self.assertEqual(len(imports), 1)
