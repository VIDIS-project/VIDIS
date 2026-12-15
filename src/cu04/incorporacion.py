"""Incorporación controlada a partir de una revisión efímera."""

import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from threading import Lock
from uuid import uuid4

from . import rcp
from .config import CATEGORICOS, diccionario_rcp
from .contracts.preparacion import fecha_dmy
from .redcap import CreationPolicy, Destination, Metadata, RedcapClient, RemoteError, RemoteField, RowContext, WriteRejected, check_context, creation_payload
from .revision import CODE_PATTERN, DECIMAL_PATTERN, canonical_decimal


@dataclass(frozen=True)
class UpdateSource:
    """Instantánea entregada por el backend propietario y su resolutor de destino."""

    execution_id: str
    actor: str
    snapshot: dict = field(repr=False)
    configuration: dict = field(repr=False)
    destination: Destination | None
    context: RowContext | None = field(repr=False)
    identity_verified: bool
    authorized: bool
    expected_metadata: Metadata | None
    configuration_ref: str
    overwrite_fields: frozenset[str] = frozenset()


@dataclass(frozen=True, kw_only=True)
class CreateSource(UpdateSource):
    policy: CreationPolicy | None
    identity: str = field(repr=False)


@dataclass(frozen=True)
class Exclusion:
    field_id: str
    option: str | None
    reason: str


@dataclass(frozen=True)
class DiffEntry:
    column: str
    kind: str
    previous: str | None = field(repr=False)
    proposed: str = field(repr=False)
    value_kind: str
    field_id: str


@dataclass(frozen=True)
class Preview:
    state: str
    code: str | None = None
    diff: tuple[DiffEntry, ...] = ()
    exclusions: tuple[Exclusion, ...] = ()
    payload: tuple[tuple[str, str], ...] = field(default=(), repr=False)


def _precondition(source: UpdateSource) -> str | None:
    if source.authorized is not True or "clinical" in source.configuration:
        return "not_authorized"
    if (source.destination is None or not source.destination.instance.strip()
            or not source.destination.project.strip() or source.expected_metadata is None):
        return "missing_destination"
    if source.identity_verified is not True or source.context is None:
        return "identity_unverified"
    snapshot = source.snapshot
    reviewed = snapshot.get("reviewedSet", {})
    version = snapshot.get("version")
    if not snapshot.get("decisions") or type(version) is not int or version < 1:
        return "review_required"
    if (snapshot.get("schemaVersion") != "1.0" or reviewed.get("schemaVersion") != "1.0"
            or snapshot.get("executionId") != source.execution_id
            or reviewed.get("executionId") != source.execution_id
            or reviewed.get("reviewVersion") != snapshot["version"]
            or reviewed.get("base", {}).get("configurationRef") != source.configuration_ref):
        return "review_changed"
    if not reviewed.get("assignments"):
        return "no_incorporable_assignments"
    return None


@dataclass(frozen=True)
class Assignment:
    """Valor aprobado y tipado, antes de elegir una columna de destino."""

    field_id: str
    option: str | None
    kind: str
    value: str = field(repr=False)


def _review_assignments(source: UpdateSource) -> tuple[tuple[Assignment, ...], tuple[Exclusion, ...]]:
    snapshot = source.snapshot
    reviewed = snapshot["reviewedSet"]
    fields = {item["fieldId"]: item for item in snapshot["fields"]}
    decisions = {item["fieldId"]: item for item in snapshot["decisions"]}
    selection = frozenset(fields)
    dictionary = diccionario_rcp(source.configuration, field_ids=selection)
    if dictionary.dictionary_ref != reviewed["base"].get("dictionaryRef"):
        raise ValueError
    rules = {rule.id: rule for rule in dictionary.fields if rule.id in selection}
    assignments = []
    exclusions = []
    seen = set()
    for item in reviewed["assignments"]:
        name = item["fieldId"]
        rule = rules[name]
        review = fields[name]
        decision = decisions[name]
        policy = rule.incorporation
        if (name in seen or rule.annotation or policy is None or policy.rule_ref != item["ruleRef"]
                or decision["version"] != item["decisionVersion"] or decision["kind"] not in ("accept", "correct", "confirm_suggestion")
                or review["state"] not in ("accepted", "corrected") or review["validation"] != "validado"
                or review["incorporation"]["state"] != "proponible"
                or review["incorporation"]["ruleRef"] != item["ruleRef"]):
            raise ValueError
        seen.add(name)
        value = decision["value"]
        if rule.kind == "checkbox":
            if item["kind"] != "checkbox" or value["kind"] != "checkbox":
                raise ValueError
            options = {}
            for entry in item["options"]:
                code, flag = entry["optionCode"], entry["value"]
                if (code in options or code not in rule.options or int(code) in rule.absence_codes
                        or type(flag) is not int or flag not in (0, 1)):
                    raise ValueError
                options[code] = flag
            # REV proyecta únicamente estados afirmados o negados del mapa aprobado.
            expected = {code: int(state == "si") for code, state in value["options"].items()
                        if state in ("si", "no")}
            if (not options or options != expected or (options.keys() != rule.options.keys()
                    and not (policy.allow_partial and review["incorporation"]["allowPartial"]))):
                raise ValueError
            assignments.extend(Assignment(name, code, "checkbox", str(flag)) for code, flag in options.items())
            exclusions.extend(Exclusion(name, code, "indeterminada") for code in rule.options if code not in options)
            continue
        if item["kind"] != "scalar" or value != item["value"]:
            raise ValueError
        kind = "code" if rule.kind in CATEGORICOS else rule.kind
        if value["kind"] != kind:
            raise ValueError
        raw = value["value"]
        if kind == "code" and re.fullmatch(CODE_PATTERN, raw):
            code = int(raw)
            rcp.validar_codigo(rule, code)
            if code in rule.absence_codes or (rule.absence and code == rule.absence.code):
                if not (rule.absence and rule.absence.code == code and decision["kind"] == "accept"
                        and item["source"] == "automatica_aceptada" and item["origins"]
                        and all(origin["mentionId"] is None for origin in item["origins"])):
                    raise ValueError
        elif kind == "number" and re.fullmatch(DECIMAL_PATTERN, raw):
            rcp.validar_numero(rule, Decimal(raw))
            raw = canonical_decimal(Decimal(raw))
        elif kind == "date_dmy":
            raw = fecha_dmy(raw).isoformat()
        elif kind == "text" and raw.strip():
            rcp.validar_texto(rule, raw)
        else:
            raise ValueError
        assignments.append(Assignment(name, None, kind, raw))

    eligible = {name for name, review in fields.items()
                if review["state"] in ("accepted", "corrected") and review["validation"] == "validado"
                and review["incorporation"]["state"] == "proponible"}
    if seen != eligible:
        raise ValueError
    for name in fields.keys() - seen:
        review = fields[name]
        reason = review["state"]
        if reason in ("accepted", "corrected"):
            reason = review["incorporation"]["state"]
        exclusions.append(Exclusion(name, None, reason))
    return tuple(assignments), tuple(sorted(exclusions, key=lambda item: (item.field_id, item.option or "")))


def _wire_column(assignment: Assignment, remote: RemoteField) -> str:
    kind = assignment.kind
    if remote.annotation:
        raise RemoteError("incompatible_metadata")
    if kind == "checkbox" and remote.kind == "checkbox" and assignment.option in remote.codes:
        return f"{remote.name}___{assignment.option}"
    if kind == "code" and remote.kind in ("yesno", "radio", "dropdown") and assignment.value in remote.codes:
        return remote.name
    if remote.kind == "text":
        if kind == "date_dmy" and remote.validation in ("date_dmy", "date_ymd"):
            return remote.name
        if kind == "text" and not remote.validation:
            return remote.name
        if kind == "number" and remote.validation in ("number", "integer"):
            number = Decimal(assignment.value)
            if ((remote.validation != "integer" or number == number.to_integral_value())
                    and (not remote.minimum or number >= Decimal(remote.minimum))
                    and (not remote.maximum or number <= Decimal(remote.maximum))):
                return remote.name
    raise RemoteError("incompatible_metadata")


def _remote_value(raw: object, kind: str, remote: RemoteField) -> str | None:
    if raw == "":
        return None
    if type(raw) is int and kind in ("checkbox", "number", "code"):
        raw = str(raw)
    if not isinstance(raw, str):
        raise ValueError
    if kind == "checkbox" and raw in ("0", "1"):
        return raw
    if kind == "code" and raw in remote.codes:
        return raw
    if kind == "number" and re.fullmatch(DECIMAL_PATTERN, raw):
        return canonical_decimal(Decimal(raw))
    if kind == "date_dmy":
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
            return date.fromisoformat(raw).isoformat()
        if remote.validation == "date_dmy":
            return fecha_dmy(raw).isoformat()
    if kind == "text":
        return raw
    raise ValueError


def _project(assignments: tuple[Assignment, ...], metadata: Metadata) -> dict[str, Assignment]:
    fields = {item.name: item for item in metadata.fields}
    if any(item.field_id not in fields for item in assignments):
        raise RemoteError("incompatible_metadata")
    columns = {_wire_column(item, fields[item.field_id]): item for item in assignments}
    if len(columns) != len(assignments):
        raise RemoteError("incompatible_metadata")
    return columns


def _diff(assignments: tuple[Assignment, ...], source: UpdateSource, metadata: Metadata,
          client: RedcapClient) -> tuple[DiffEntry, ...]:
    fields = {item.name: item for item in metadata.fields}
    columns = _project(assignments, metadata)
    remote = client.read_row(source.destination, metadata, source.context, tuple(columns))
    entries = []
    for column, assignment in columns.items():
        try:
            previous = _remote_value(remote.get(column), assignment.kind, fields[assignment.field_id])
        except ValueError:
            entries.append(DiffEntry(column, "desconocido", None, assignment.value, assignment.kind, assignment.field_id))
            continue
        kind = "igual" if previous == assignment.value else "relleno" if previous is None else "conflicto"
        entries.append(DiffEntry(column, kind, previous, assignment.value, assignment.kind, assignment.field_id))
    return tuple(entries)


def _prepare(source: UpdateSource, client: RedcapClient) -> Preview:
    issue = _precondition(source)
    if issue:
        return Preview("no_autorizada" if issue == "not_authorized" else "bloqueada", issue)
    if isinstance(source, CreateSource):
        policy = source.policy
        if policy is None:
            return Preview("bloqueada", "creation_not_configured")
        if not re.fullmatch(policy.identity_pattern, source.identity):
            return Preview("bloqueada", "identity_unverified")
        if (source.context.record != "" if policy.auto_number else not policy.valid_record(source.context.record)):
            return Preview("bloqueada", "invalid_creation_id")
    try:
        assignments, exclusions = _review_assignments(source)
    except (ValueError, KeyError, TypeError):
        return Preview("bloqueada", "invalid_assignment")
    try:
        metadata = client.read_metadata(source.destination)
        if metadata != source.expected_metadata or metadata.project != source.destination.project:
            raise RemoteError("metadata_changed")
        if isinstance(source, CreateSource):
            return _creation_preview(source, client, metadata, assignments, exclusions)
        check_context(metadata, source.context, {item.field_id for item in assignments})
        diff = _diff(assignments, source, metadata, client)
    except RemoteError as error:
        return Preview("bloqueada", error.code)
    except Exception:
        return Preview("bloqueada", "remote_read_failed")
    if any(entry.kind == "desconocido" for entry in diff):
        return Preview("bloqueada", "remote_value_unknown", diff, exclusions)
    if all(entry.kind == "igual" for entry in diff):
        return Preview("sin_cambios", None, diff, exclusions)
    if any(entry.kind == "conflicto" and entry.column not in source.overwrite_fields for entry in diff):
        return Preview("bloqueada", "overwrite_blocked", diff, exclusions)
    return Preview("pendiente_confirmacion", None, diff, exclusions)


def _creation_preview(source: CreateSource, client: RedcapClient, metadata: Metadata,
                      assignments: tuple[Assignment, ...], exclusions: tuple[Exclusion, ...]) -> Preview:
    columns = _project(assignments, metadata)
    changes = {column: item.value for column, item in columns.items()}
    policy = source.policy
    payload = creation_payload(metadata, policy, source.context, source.identity, changes)
    matches, id_taken = client.lookup_creation(source.destination, policy, source.identity,
                                               source.context.record or None)
    if len(matches) > 1:
        raise RemoteError("ambiguous_identity")
    if matches:
        raise RemoteError("duplicate_identity")
    if id_taken:
        raise RemoteError("creation_id_conflict")
    diff = tuple(DiffEntry(column, "relleno", None, item.value, item.kind, item.field_id)
                 for column, item in columns.items())
    return Preview("pendiente_confirmacion", None, diff, exclusions, tuple(payload.items()))


def prepare_update(source: UpdateSource, client: RedcapClient) -> Preview:
    if isinstance(source, CreateSource):
        return Preview("bloqueada", "invalid_operation")
    return _prepare(source, client)


def prepare_create(source: CreateSource, client: RedcapClient) -> Preview:
    return _prepare(source, client)


@dataclass(frozen=True)
class Observation:
    column: str
    matches: bool | None
    value: str | None = field(repr=False)


@dataclass(frozen=True)
class Operation:
    preview: Preview
    id: str | None = None
    version: int | None = None
    execution_id: str | None = None
    review_version: int | None = None
    actor: str | None = None
    prepared_at: datetime | None = None
    dispatch_at: datetime | None = None
    finished_at: datetime | None = None
    observations: tuple[Observation, ...] = ()
    context: RowContext | None = field(default=None, repr=False)
    checking: bool = False
    kind: str = "actualizacion"
    destination: Destination | None = None
    record_id: str | None = field(default=None, repr=False)


type TargetKey = tuple[Destination, RowContext | str]
type AttemptKey = tuple[str, int, TargetKey] | str


def _target(source: UpdateSource) -> TargetKey:
    return source.destination, source.identity if isinstance(source, CreateSource) else source.context


@dataclass
class _Plan:
    operation: Operation
    source: UpdateSource
    generation: int
    acknowledged: bool = False
    reconciling: bool = False
    receipt_id: str | None = field(default=None, repr=False)

    @property
    def target(self) -> TargetKey:
        return _target(self.source)

    @property
    def attempt(self) -> AttemptKey:
        if isinstance(self.source, CreateSource):
            return self.operation.id
        return self.operation.execution_id, self.operation.review_version, self.target


def _blocked(code: str) -> Operation:
    return Operation(Preview("bloqueada", code))


class UpdateSession:
    """Estado de una sesión. El backend publica cambios de vigencia por esta puerta.

    La transición a enviada es el punto de admisión de la escritura. Un cierre
    posterior revoca el acceso al resultado, pero una operación admitida puede
    haber producido efectos. El transporte se ejecuta fuera del bloqueo.
    """

    def __init__(self, client: RedcapClient, *, live: Callable[[], bool] = lambda: True,
                 permits: Callable[[UpdateSource], bool] = lambda _source: True):
        self._client = client
        self._live = live
        self._permits = permits
        self._lock = Lock()
        self._closed = False
        self._source: UpdateSource | None = None
        self._generation = 0
        self._version = 0
        self._plans: dict[str, _Plan] = {}
        self._pending: _Plan | None = None
        self._active: dict[TargetKey, _Plan] = {}
        self._attempts: dict[AttemptKey, _Plan] = {}

    def publish(self, source: UpdateSource | None) -> int:
        """Publica una nueva instantánea confiable de revisión, destino y permiso."""
        snapshot = deepcopy(source)
        with self._lock:
            if not self._closed and snapshot != self._source:
                self._source = snapshot
                self._generation += 1
                self._invalidate_pending("source_changed")
            return self._generation

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._source = None
            self._plans.clear()
            self._pending = None
            self._active.clear()
            self._attempts.clear()

    def get(self, operation_id: str) -> Operation:
        with self._lock:
            plan = self._plans.get(operation_id)
            return plan.operation if plan else _blocked("operation_unavailable")

    def recoverable(self, execution_id: str) -> tuple[Operation, ...]:
        with self._lock:
            observed = {plan.operation.id: plan for plan in self._attempts.values()}
            observed.update((plan.operation.id, plan) for plan in self._active.values())
            return tuple(plan.operation for plan in observed.values() if plan.operation.execution_id == execution_id)

    def _existing(self, source: UpdateSource) -> Operation | None:
        target = _target(source)
        key = source.execution_id, source.snapshot["version"], target
        attempt = self._attempts.get(key)
        if attempt:
            return attempt.operation
        active = self._active.get(target)
        if active:
            return _blocked(self._active_code(active))
        return None

    @staticmethod
    def _active_code(plan: _Plan) -> str:
        uncertain = plan.operation.preview.state == "resultado_incierto"
        if isinstance(plan.source, CreateSource):
            return "unresolved_creation" if uncertain else "creation_in_progress"
        return "unresolved_update" if uncertain else "update_in_progress"

    def _invalidate_pending(self, code: str) -> None:
        if self._pending and self._pending.operation.preview.state == "pendiente_confirmacion":
            self._transition(self._pending, "bloqueada", code)
        self._pending = None

    def prepare(self, expected_generation: int | None = None) -> Operation:
        with self._lock:
            source = self._source
            generation = self._generation
            if source is None or not self._live():
                return _blocked("operation_unavailable")
            if expected_generation is not None and expected_generation != generation:
                return _blocked("source_changed")
            issue = _precondition(source)
            if not issue and not self._permits(source):
                return Operation(Preview("no_autorizada", "not_authorized"))
            if not issue:
                existing = self._existing(source)
                if existing:
                    return existing

        preview = _prepare(source, self._client)
        kind = "alta" if isinstance(source, CreateSource) else "actualizacion"

        with self._lock:
            if self._closed or not self._live() or generation != self._generation:
                return _blocked("source_changed")
            if issue:
                return Operation(preview, kind=kind)
            if not self._permits(source):
                return Operation(Preview("no_autorizada", "not_authorized"))
            existing = self._existing(source)
            if existing:
                return existing
            if self._pending and self._pending.operation.preview == preview:
                return self._pending.operation
            self._invalidate_pending("preview_superseded")
            if preview.state != "pendiente_confirmacion":
                return Operation(preview, kind=kind)
            self._version += 1
            operation = Operation(
                preview, uuid4().hex, self._version, source.execution_id,
                source.snapshot["version"], source.actor, datetime.now(timezone.utc), context=source.context,
                kind=kind, destination=source.destination,
            )
            self._pending = _Plan(operation, source, generation)
            self._plans[operation.id] = self._pending
            return operation

    def _transition(self, plan: _Plan, state: str, code: str | None = None) -> Operation:
        preview = replace(plan.operation.preview, state=state, code=code)
        plan.operation = replace(plan.operation, preview=preview, checking=False)
        return plan.operation

    def confirm(self, operation_id: str, version: int, *, conflicts: frozenset[str] = frozenset()) -> Operation:
        with self._lock:
            plan = self._plans.get(operation_id)
            if not plan or not self._live():
                return _blocked("operation_unavailable")
            operation = plan.operation
            if type(version) is not int or operation.version != version:
                return _blocked("confirmation_changed")
            existing = self._attempts.get(plan.attempt)
            if existing:
                return existing.operation
            if operation.preview.state != "pendiente_confirmacion":
                return operation
            if plan.generation != self._generation:
                return self._transition(plan, "bloqueada", "source_changed")
            if not self._permits(plan.source):
                return self._transition(plan, "no_autorizada", "not_authorized")
            if plan.target in self._active:
                if self._active[plan.target] is plan:
                    return operation
                return _blocked(self._active_code(self._active[plan.target]))
            required = {entry.column for entry in operation.preview.diff if entry.kind == "conflicto"}
            if conflicts != required:
                return _blocked("conflict_confirmation_required")
            self._active[plan.target] = plan
            plan.operation = replace(operation, checking=True)

        fresh = _prepare(plan.source, self._client)

        with self._lock:
            if self._closed:
                return _blocked("operation_unavailable")
            if plan.generation != self._generation:
                del self._active[plan.target]
                return self._transition(plan, "bloqueada", "source_changed")
            if fresh != operation.preview:
                del self._active[plan.target]
                code = fresh.code if fresh.code and fresh.diff == () else "diff_changed"
                return self._transition(plan, "bloqueada", code)
            if not self._permits(plan.source) or not self._live():
                del self._active[plan.target]
                return self._transition(plan, "no_autorizada", "not_authorized")
            self._attempts[plan.attempt] = plan
            self._transition(plan, "enviada_pendiente_verificacion")
            plan.operation = replace(plan.operation, dispatch_at=datetime.now(timezone.utc))

        source = plan.source
        changes = {item.column: item.proposed for item in fresh.diff if item.kind != "igual"}
        try:
            if isinstance(source, CreateSource):
                plan.receipt_id = self._client.create_record(source.destination, source.policy, dict(fresh.payload),
                                                             plan.operation.id)
                if source.context.record and source.context.record != plan.receipt_id:
                    raise RemoteError("write_unconfirmed")
            else:
                self._client.update_existing(source.destination, source.expected_metadata, source.context, changes)
        except WriteRejected:
            return self._finish(plan, "fallida", "write_rejected")
        except Exception:
            return self._finish(plan, "resultado_incierto", "write_unconfirmed")
        with self._lock:
            plan.acknowledged = True
        return self._verify(plan, reconcile=False)

    def _read_authorized(self, plan: _Plan, *, reconcile: bool = False) -> bool:
        current = self._source
        if (not self._live() or current is None or current.execution_id != plan.operation.execution_id
                or not self._permits(plan.source)):
            return False
        if reconcile:
            return True
        return (current.authorized is True and current.identity_verified is True
                and _target(current) == plan.target and current.context == plan.source.context)

    def _finish_locked(self, plan: _Plan, state: str, code: str | None,
                       observations: tuple[Observation, ...] = ()) -> Operation:
        plan.reconciling = False
        if self._closed:
            return _blocked("operation_unavailable")
        self._transition(plan, state, code)
        plan.operation = replace(plan.operation, observations=observations, finished_at=datetime.now(timezone.utc))
        if state != "resultado_incierto":
            del self._active[plan.target]
        return plan.operation

    def _finish(self, plan: _Plan, state: str, code: str | None) -> Operation:
        with self._lock:
            return self._finish_locked(plan, state, code)

    def _observe(self, plan: _Plan, *, reconcile: bool) -> tuple[tuple[Observation, ...], str | None]:
        source = plan.source
        metadata = source.expected_metadata
        if reconcile and self._client.read_metadata(source.destination) != metadata:
            raise RemoteError("metadata_changed")
        changed = tuple(item for item in plan.operation.preview.diff if item.kind != "igual")
        record_id = None
        context = source.context
        if isinstance(source, CreateSource):
            policy = source.policy
            matches, _ = self._client.lookup_creation(source.destination, policy, source.identity, context.record or None)
            if len(matches) != 1:
                raise RemoteError("creation_lookup_inconclusive")
            record_id, reference = matches[0]
            if (reference != plan.operation.id or not policy.valid_record(record_id)
                    or (context.record and record_id != context.record)
                    or (plan.acknowledged and record_id != plan.receipt_id)):
                raise RemoteError("creation_lookup_inconclusive")
            context = replace(context, record=record_id)
            changed = (DiffEntry(policy.identity_field, "relleno", None, source.identity, "text",
                                 policy.identity_field), *changed)
        observed = self._client.read_row(source.destination, metadata, context, tuple(item.column for item in changed))
        fields = {item.name: item for item in metadata.fields}
        observations = []
        for item in changed:
            try:
                value = _remote_value(observed.get(item.column), item.value_kind, fields[item.field_id])
            except ValueError:
                observations.append(Observation(item.column, None, None))
            else:
                observations.append(Observation(item.column, value == item.proposed, value))
        return tuple(observations), record_id

    def _verify(self, plan: _Plan, *, reconcile: bool) -> Operation:
        with self._lock:
            if not self._read_authorized(plan, reconcile=reconcile):
                return self._finish_locked(plan, "resultado_incierto", "verification_unavailable")
        try:
            observations, record_id = self._observe(plan, reconcile=reconcile)
        except Exception:
            return self._finish(plan, "resultado_incierto", "verification_unavailable")
        with self._lock:
            if not self._read_authorized(plan, reconcile=reconcile):
                return self._finish_locked(plan, "resultado_incierto", "verification_unavailable")
            plan.operation = replace(plan.operation, record_id=record_id)
            if all(item.matches is True for item in observations):
                return self._finish_locked(plan, "verificada", None, observations)
            if plan.acknowledged and all(item.matches is not None for item in observations):
                return self._finish_locked(plan, "discrepancia", "verification_mismatch", observations)
            return self._finish_locked(plan, "resultado_incierto", "verification_inconclusive", observations)

    def reconcile(self, operation_id: str) -> Operation:
        with self._lock:
            plan = self._plans.get(operation_id)
            if not plan:
                return _blocked("operation_unavailable")
            if plan.operation.preview.state != "resultado_incierto" or plan.reconciling:
                return plan.operation
            if not self._read_authorized(plan, reconcile=True):
                return _blocked("verification_unavailable")
            plan.reconciling = True
        return self._verify(plan, reconcile=True)
