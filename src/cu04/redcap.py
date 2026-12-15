"""Límite REDCap para el intercambio sintético de INC-001."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class Destination:
    instance: str
    project: str


@dataclass(frozen=True)
class RowContext:
    record: str = field(repr=False)
    event: str | None = None
    instrument: str | None = None
    instance: int | None = None


@dataclass(frozen=True)
class RemoteField:
    name: str
    form: str
    kind: str
    codes: tuple[str, ...] = ()
    validation: str = ""
    minimum: str = ""
    maximum: str = ""
    annotation: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    label: str = ""

    def __post_init__(self):
        object.__setattr__(self, "codes", tuple(sorted(self.codes)))
        object.__setattr__(self, "choices", tuple(sorted(self.choices)))


@dataclass(frozen=True)
class Metadata:
    project: str
    identifier: str
    longitudinal: bool
    fields: tuple[RemoteField, ...]
    mappings: tuple[tuple[str, str], ...] = ()
    repetitions: tuple[tuple[str, str], ...] = ()
    auto_number: bool = False

    def __post_init__(self):
        object.__setattr__(self, "fields", tuple(sorted(self.fields, key=lambda item: item.name)))
        object.__setattr__(self, "mappings", tuple(sorted(self.mappings)))
        object.__setattr__(self, "repetitions", tuple(sorted(self.repetitions)))


@dataclass(frozen=True)
class CreationPolicy:
    """Reglas de un proyecto ficticio. Sin patrón de ID, el destino lo asigna."""

    identity_field: str
    identity_pattern: str
    record_pattern: str | None
    event: str | None
    required_columns: frozenset[str]

    @property
    def auto_number(self) -> bool:
        return self.record_pattern is None

    def valid_record(self, record: str) -> bool:
        pattern = r"[1-9][0-9]*" if self.auto_number else self.record_pattern
        return bool(re.fullmatch(pattern, record))


_SAFE_CODES = frozenset({
    "invalid_row_context", "incompatible_metadata", "metadata_changed", "record_not_found",
    "ambiguous_record", "record_unconfirmed", "remote_access_denied", "remote_read_failed",
    "metadata_unavailable", "write_rejected", "write_unconfirmed", "creation_lookup_inconclusive",
    "duplicate_identity", "ambiguous_identity", "creation_id_conflict", "creation_minimum_missing",
})


class RemoteError(Exception):
    """Diagnóstico seguro del límite remoto."""

    def __init__(self, code: str):
        self.code = code if code in _SAFE_CODES else "remote_read_failed"
        super().__init__(self.code)


class RedcapClient(Protocol):
    def read_metadata(self, destination: Destination) -> Metadata: ...

    def read_row(self, destination: Destination, metadata: Metadata, context: RowContext,
                 columns: tuple[str, ...]) -> dict[str, object]: ...

    def update_existing(self, destination: Destination, metadata: Metadata, context: RowContext,
                        changes: dict[str, str]) -> None: ...


    def lookup_creation(self, destination: Destination, policy: CreationPolicy, identity: str,
                        record: str | None) -> tuple[tuple[tuple[str, str | None], ...], bool]: ...

    def create_record(self, destination: Destination, policy: CreationPolicy,
                      payload: dict[str, str], reference: str) -> str: ...


class WriteRejected(RemoteError):
    """El doble acredita que la petición se rechazó sin efectos."""


type FormTransport = Callable[[Destination, dict[str, str]], object]

_EVENT = "redcap_event_name"
_INSTRUMENT = "redcap_repeat_instrument"
_INSTANCE = "redcap_repeat_instance"
_CONTEXT_COLUMNS = frozenset({_EVENT, _INSTRUMENT, _INSTANCE})
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_CODE = re.compile(r"0|-?[1-9][0-9]*")
_REFERENCE = re.compile(r"[a-f0-9]{32}")
_DECIMAL = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")


def check_context(metadata: Metadata, context: RowContext, fields: set[str], *, unassigned_id: bool = False) -> None:
    event = context.event or ""
    if ((not unassigned_id and not context.record.strip()) or (context.event is not None) != metadata.longitudinal
            or (metadata.longitudinal and not event)
            or (context.instrument is not None and not context.instrument)
            or (context.instance is not None and (type(context.instance) is not int or context.instance < 1))):
        raise RemoteError("invalid_row_context")

    forms = {item.name: item.form for item in metadata.fields}
    for name in fields:
        if name == metadata.identifier or name not in forms:
            raise RemoteError("incompatible_metadata")
        form = forms[name]
        if metadata.longitudinal and (event, form) not in metadata.mappings:
            raise RemoteError("invalid_row_context")
        instrument = form if (event, form) in metadata.repetitions else None
        repeated = instrument is not None or (event, "") in metadata.repetitions
        if context.instrument != instrument or (context.instance is not None) != repeated:
            raise RemoteError("invalid_row_context")


def _rows(data: object) -> list[dict]:
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise ValueError
    return data


def _text(data: dict, key: str, *, optional: bool = False) -> str:
    value = data.get(key, "") if optional else data[key]
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError
    return value


def _canonical_bound(raw: str) -> str:
    if not raw:
        return ""
    number = Decimal(raw)
    if not number:
        return "0"
    plain = format(number, "f")
    return plain.rstrip("0").rstrip(".") if "." in plain else plain


def _parse_field(data: dict) -> RemoteField:
    name = _text(data, "field_name")
    form = _text(data, "form_name")
    kind = _text(data, "field_type")
    if not _NAME.fullmatch(name) or name in _CONTEXT_COLUMNS or not _NAME.fullmatch(form):
        raise ValueError
    raw_choices = _text(data, "select_choices_or_calculations", optional=True)
    choices = []
    if kind == "yesno" and not raw_choices:
        choices = [("0", ""), ("1", "")]
    elif kind in ("checkbox", "radio", "dropdown", "yesno"):
        for option in raw_choices.split("|"):
            code, label = (part.strip() for part in option.split(",", 1))
            if not _CODE.fullmatch(code) or not label:
                raise ValueError
            choices.append((code, label))
    codes = tuple(code for code, _ in choices)
    if len(codes) != len(set(codes)):
        raise ValueError
    validation = _text(data, "text_validation_type_or_show_slider_number", optional=True)
    minimum = _text(data, "text_validation_min", optional=True)
    maximum = _text(data, "text_validation_max", optional=True)
    if validation in ("number", "integer"):
        if any(bound and not _DECIMAL.fullmatch(bound) for bound in (minimum, maximum)):
            raise ValueError
        minimum = _canonical_bound(minimum)
        maximum = _canonical_bound(maximum)
        if minimum and maximum and Decimal(minimum) > Decimal(maximum):
            raise ValueError
    return RemoteField(name, form, kind, codes, validation, minimum, maximum,
                       _text(data, "field_annotation", optional=True), tuple(choices),
                       _text(data, "field_label", optional=True))


def _identity(metadata: Metadata, context: RowContext) -> dict[str, str]:
    identity = {metadata.identifier: context.record}
    if context.event is not None:
        identity[_EVENT] = context.event
    if context.instance is not None:
        identity[_INSTRUMENT] = context.instrument or ""
        identity[_INSTANCE] = str(context.instance)
    return identity


def _column_fields(metadata: Metadata) -> dict[str, str]:
    columns = {}
    for item in metadata.fields:
        if item.name == metadata.identifier or item.name in _CONTEXT_COLUMNS or item.annotation:
            continue
        if item.kind == "checkbox":
            names = tuple(f"{item.name}___{code}" for code in item.codes)
        elif item.kind in ("text", "yesno", "radio", "dropdown"):
            names = (item.name,)
        else:
            continue
        if any(name in columns or name == metadata.identifier or name in _CONTEXT_COLUMNS for name in names):
            raise RemoteError("incompatible_metadata")
        columns.update(dict.fromkeys(names, item.name))
    return columns


def creation_payload(metadata: Metadata, policy: CreationPolicy, context: RowContext,
                     identity: str, changes: dict[str, str]) -> dict[str, str]:
    columns = _column_fields(metadata)
    identity_field = next((item for item in metadata.fields if item.name == policy.identity_field), None)
    if (metadata.auto_number != policy.auto_number or identity_field is None
            or identity_field.kind != "text" or identity_field.validation or policy.identity_field not in columns
            or policy.identity_field in changes or not policy.required_columns <= columns.keys()
            or policy.identity_field in policy.required_columns or not changes or not changes.keys() <= columns.keys()):
        raise RemoteError("incompatible_metadata")
    if not policy.required_columns <= changes.keys():
        raise RemoteError("creation_minimum_missing")
    if (context.event != policy.event or context.instrument is not None or context.instance is not None):
        raise RemoteError("invalid_row_context")
    check_context(metadata, context, {policy.identity_field, *(columns[name] for name in changes)},
                  unassigned_id=policy.auto_number)
    row = _identity(metadata, context)
    if policy.auto_number:
        del row[metadata.identifier]
    return {**row, policy.identity_field: identity, **changes}


class SyntheticRedcapAdapter:
    """Codifica formularios para un transporte inyectado de pruebas.

    El contrato de proyecto del doble incluye el campo identificador. Los
    parámetros de importación requieren validar la instalación real. El doble
    rechaza una fila desaparecida incluso entre la lectura previa y el envío.
    """

    def __init__(self, transport: FormTransport):
        self._transport = transport

    def _send(self, destination: Destination, form: dict[str, str], *, writing: bool = False) -> object:
        try:
            return self._transport(destination, {**form, "format": "json", "returnFormat": "json"})
        except WriteRejected:
            failure = "write_rejected" if writing else "remote_read_failed"
        except PermissionError:
            failure = "write_unconfirmed" if writing else "remote_access_denied"
        except Exception:
            failure = "write_unconfirmed" if writing else "remote_read_failed"
        if failure == "write_rejected":
            raise WriteRejected(failure)
        raise RemoteError(failure)

    def read_metadata(self, destination: Destination) -> Metadata:
        try:
            project_data = self._send(destination, {"content": "project"})
            if not isinstance(project_data, dict):
                raise ValueError
            project = _text(project_data, "project_id")
            identifier = _text(project_data, "record_id_field")
            longitudinal = project_data["is_longitudinal"]
            auto_number = project_data.get("synthetic_auto_number", False)
            if type(auto_number) is not bool:
                raise ValueError
            if project != destination.project or type(longitudinal) is not int or longitudinal not in (0, 1):
                raise ValueError

            fields = tuple(_parse_field(item) for item in _rows(self._send(destination, {"content": "metadata"})))
            names = {item.name for item in fields}
            forms = {item.form for item in fields}
            if identifier not in names or len(names) != len(fields):
                raise ValueError
            mappings = ()
            if longitudinal:
                mappings = tuple((_text(item, "unique_event_name"), _text(item, "form"))
                                 for item in _rows(self._send(destination, {"content": "formEventMapping"})))
                if not mappings or any(form not in forms for _, form in mappings):
                    raise ValueError
            repetitions = tuple((_text(item, "event_name", optional=True), _text(item, "form_name", optional=True))
                                for item in _rows(self._send(destination, {"content": "repeatingFormsEvents"})))
            events = {event for event, _ in mappings}
            if (len(set(mappings)) != len(mappings) or len(set(repetitions)) != len(repetitions)
                    or any((event not in events if longitudinal else bool(event) or not form)
                           or (form and (form not in forms or (longitudinal and (event, form) not in mappings)))
                           for event, form in repetitions)):
                raise ValueError
            return Metadata(project, identifier, bool(longitudinal), fields, mappings, repetitions, auto_number)
        except (KeyError, ValueError):
            pass
        raise RemoteError("metadata_unavailable")

    def read_row(self, destination: Destination, metadata: Metadata, context: RowContext,
                 columns: tuple[str, ...]) -> dict[str, object]:
        fields = _column_fields(metadata)
        if metadata.project != destination.project or not set(columns) <= fields.keys():
            raise RemoteError("incompatible_metadata")
        bases = {fields[column] for column in columns}
        check_context(metadata, context, bases)
        names = (metadata.identifier, *sorted(bases))
        form = {"content": "record", "action": "export", "type": "flat", "rawOrLabel": "raw",
                "records[0]": context.record}
        form.update({f"fields[{index}]": name for index, name in enumerate(names)})
        if context.event is not None:
            form["events[0]"] = context.event
        result = self._send(destination, form)
        if not isinstance(result, list) or any(
                not isinstance(item, dict) or item.get(metadata.identifier) != context.record for item in result):
            raise RemoteError("record_unconfirmed")
        wanted = _identity(metadata, context)
        matches = []
        for row in result:
            instance = row.get(_INSTANCE, "")
            if type(instance) is int:
                instance = str(instance)
            if (row.get(_EVENT, "") == wanted.get(_EVENT, "")
                    and row.get(_INSTRUMENT, "") == wanted.get(_INSTRUMENT, "")
                    and instance == wanted.get(_INSTANCE, "")):
                matches.append(row)
        if len(matches) > 1:
            raise RemoteError("ambiguous_record")
        if not matches:
            raise RemoteError("record_unconfirmed")
        return {name: matches[0][name] for name in columns if name in matches[0]}

    def update_existing(self, destination: Destination, metadata: Metadata, context: RowContext,
                        changes: dict[str, str]) -> None:
        try:
            columns = _column_fields(metadata)
            if (metadata.project != destination.project or not changes or not changes.keys() <= columns.keys()
                    or any(not isinstance(value, str) or not value.strip() for value in changes.values())):
                raise RemoteError("incompatible_metadata")
            check_context(metadata, context, {columns[name] for name in changes})
        except RemoteError:
            raise WriteRejected("write_rejected") from None
        row = {**_identity(metadata, context), **changes}
        form = {"content": "record", "action": "import", "type": "flat", "overwriteBehavior": "normal",
                "forceAutoNumber": "false", "dateFormat": "YMD", "returnContent": "count",
                "data": json.dumps([row], ensure_ascii=False)}
        result = self._send(destination, form, writing=True)
        if not isinstance(result, dict) or type(result.get("count")) is not int or result["count"] != 1:
            raise RemoteError("write_unconfirmed")


    def lookup_creation(self, destination: Destination, policy: CreationPolicy, identity: str,
                        record: str | None) -> tuple[tuple[tuple[str, str | None], ...], bool]:
        form = {"content": "record", "action": "syntheticCreationLookup",
                "identityField": policy.identity_field, "identity": identity}
        if record is not None:
            form["recordId"] = record
        try:
            result = self._send(destination, form)
            if (not isinstance(result, dict) or result.get("complete") is not True
                    or type(result.get("idTaken")) is not bool or not isinstance(result.get("matches"), list)):
                raise ValueError
            matches = []
            for item in _rows(result["matches"]):
                record_id = _text(item, "recordId")
                reference = item["reference"]
                if reference is not None and (not isinstance(reference, str) or not _REFERENCE.fullmatch(reference)):
                    raise ValueError
                matches.append((record_id, reference))
            return tuple(matches), result["idTaken"]
        except (KeyError, ValueError, RemoteError):
            raise RemoteError("creation_lookup_inconclusive") from None

    def create_record(self, destination: Destination, policy: CreationPolicy,
                      payload: dict[str, str], reference: str) -> str:
        # Acciones del transporte de ensayo. Su semántica se valida aparte de la API real.
        result = self._send(destination, {
            "content": "record", "action": "syntheticCreate", "dateFormat": "YMD",
            "forceAutoNumber": str(policy.auto_number).lower(), "reference": reference,
            "data": json.dumps([payload], ensure_ascii=False),
        }, writing=True)
        record = result.get("recordId") if isinstance(result, dict) else None
        if not isinstance(record, str) or not policy.valid_record(record):
            raise RemoteError("write_unconfirmed")
        return record
