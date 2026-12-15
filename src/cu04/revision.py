"""Decisiones efímeras de revisión sobre las entregas del recorrido automático."""

import json
import re
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Literal

from . import rcp
from .config import CATEGORICOS, CampoRCP, diccionario_rcp
from .contracts.clinico import ResultadoClinico, SalidaClinica
from .contracts.documental import EntradaColeccion, EntradaTexto, EntregaDocumental
from .contracts.preparacion import APLICABILIDAD_VISIBILIDAD, EntregaPreparacion, ResultadoCampoV2, fecha_dmy
from .evaluador_visibilidad import (
    ErrorEvaluacion, ValorCampo, evaluar_condicion_v2_0, parsear_condicion_simple, parsear_expresion,
)

type CommandKind = Literal[
    "accept", "correct", "reject", "leave_empty",
    "undo", "confirm_suggestion",
]
type Origin = tuple[str, str | None]
type OptionStates = tuple[tuple[str, str], ...]
type OperandRef = tuple[str, str | None]

OPTION_STATES = {"marcada": "si", "no_marcada": "no", "indeterminada": "sin_determinar"}
CODE_PATTERN = r"(?:0|-?[1-9][0-9]*)"
REVIEW_STATES = {"confirm_suggestion": "accepted", "accept": "accepted", "correct": "corrected", "reject": "rejected", "leave_empty": "empty"}
OPTION_LABELS = {"si": "Sí", "no": "No", "sin_determinar": "Sin determinar"}
OPTION_OPERANDS = {"si": True, "no": False, "sin_determinar": None}
DECIMAL_PATTERN = r"[+-]?[0-9]+(?:\.[0-9]+)?"


class InvalidCommand(ValueError):
    pass


class InvalidValue(ValueError):
    pass


class VersionConflict(ValueError):
    def __init__(self, current_version: int):
        self.current_version = current_version


@dataclass(frozen=True)
class Value:
    kind: str
    data: str | OptionStates

    def to_json(self) -> dict:
        if self.kind == "checkbox":
            return {"kind": self.kind, "options": dict(self.data)}
        return {"kind": self.kind, "value": self.data}


@dataclass(frozen=True)
class Command:
    field_id: str
    expected_version: int
    kind: CommandKind
    value: dict | None = None
    suggestion_origin: Origin | None = None
    suggestion_origins: tuple[Origin, ...] = ()


@dataclass(frozen=True)
class Decision:
    field_id: str
    kind: Literal["accept", "correct", "reject", "leave_empty", "confirm_suggestion"]
    original_value: Value | None
    value: Value | None
    original_origins: tuple[Origin, ...]
    actor: str
    decided_at: datetime
    version: int
    source: Literal["humana"] = "humana"
    suggestion_origins: tuple[Origin, ...] = ()


@dataclass(frozen=True)
class Invalidation:
    at_version: int
    caused_by_field_id: str
    previous_decision: Decision


@dataclass(frozen=True)
class ReviewSnapshot:
    execution_id: str
    version: int = 0
    decisions: tuple[Decision, ...] = ()
    invalidations: tuple[Invalidation, ...] = ()


@dataclass(frozen=True)
class ReviewOperation:
    changed: bool
    review: ReviewSnapshot
    invalidated_field_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewedSet:
    execution_id: str
    review_version: int
    document_delivery_id: str
    configuration_ref: str
    dictionary_ref: str
    preparation_version: str
    assignments: tuple[dict, ...]

    def to_json(self) -> dict:
        return {
            "schemaVersion": "1.3" if self.preparation_version in ("1.3", "2.3") else
            "1.2" if self.preparation_version in ("1.2", "2.2") else "1.1" if self.preparation_version in ("1.1", "2.1") else "1.0",
            "executionId": self.execution_id, "reviewVersion": self.review_version,
            "base": {"documentDeliveryId": self.document_delivery_id, "configurationRef": self.configuration_ref,
                     "dictionaryRef": self.dictionary_ref, "preparationVersion": self.preparation_version},
            "assignments": list(deepcopy(self.assignments)),
        }


def _references(expression: str) -> tuple[OperandRef, ...]:
    try:
        parts = [parsear_condicion_simple(part) for part in parsear_expresion(expression)]
    except ErrorEvaluacion:
        return ()
    return tuple(dict.fromkeys((field_id, option) for _, field_id, _, _, option in parts))


def _origins_json(origins: tuple[Origin, ...]) -> list[dict]:
    return [{"resultId": result_id, "mentionId": mention_id} for result_id, mention_id in origins]


def _origins(field_or_option) -> tuple[Origin, ...]:
    return tuple((origin.resultado_id, origin.mencion_id) for origin in field_or_option.origenes)


def canonical_decimal(number: Decimal) -> str:
    if not number:
        return "0"
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _checkbox(states: dict[str, str]) -> Value:
    return Value("checkbox", tuple(sorted(states.items(), key=lambda pair: int(pair[0]))))


def _validate_value(regla: CampoRCP, value: dict | None, *, automatic_absence: bool = False, solo_revision: bool = False) -> Value:
    if regla.kind in (None, "calc", "descriptive") or regla.annotation:
        raise InvalidValue("El campo no admite asignaciones.")
    kind = "code" if regla.kind in CATEGORICOS and regla.kind != "checkbox" else regla.kind
    if not isinstance(value, dict) or value.get("kind") != kind:
        raise InvalidValue("El tipo de valor no corresponde al campo.")
    if kind == "checkbox":
        options = value.get("options")
        if (not regla.options or not isinstance(options, dict) or options.keys() != regla.options.keys()
                or any(state not in OPTION_STATES.values() for state in options.values())
                or any(code in regla.absence_codes and state != "sin_determinar"
                       for code, state in ((int(c), s) for c, s in options.items()))):
            raise InvalidValue("Indica un estado válido para cada opción del campo.")
        return _checkbox(options)
    raw = value.get("value")
    if not isinstance(raw, str):
        raise InvalidValue("El valor debe representarse como texto.")
    try:
        if kind == "code":
            if not re.fullmatch(CODE_PATTERN, raw) or raw not in regla.options:
                raise ValueError("El código ajeno al campo o su formato no es válido.")
            code = int(raw)
            rcp.validar_codigo(regla, code)
            if (code in regla.absence_codes or (regla.absence and code == regla.absence.code)) and not automatic_absence:
                raise ValueError("El código está reservado a la ausencia documental.")
        elif kind == "date_dmy":
            try:
                date = fecha_dmy(raw)
            except ValueError:
                raise ValueError("Introduce una fecha de calendario válida.") from None
            raw = f"{date.day:02}/{date.month:02}/{date.year:04}"
        elif kind == "number":
            if not re.fullmatch(DECIMAL_PATTERN, raw):
                raise ValueError("Introduce un decimal finito sin exponente.")
            number = Decimal(raw)
            rcp.validar_numero(regla, number)
            raw = canonical_decimal(number)
        elif kind == "text":
            if not raw.strip():
                raise ValueError("El texto debe contener algún carácter no blanco.")
            rcp.validar_texto(regla, raw, solo_revision=solo_revision)
    except ValueError as error:
        raise InvalidValue(str(error)) from None
    return Value(kind, raw)


def texto_clinico_revisable(regla: CampoRCP, resultados: Sequence[ResultadoClinico]) -> Value | None:
    if not regla.review_only or regla.kind != "text" or len(resultados) != 1:
        return None
    resultado, = resultados
    if (resultado.evaluacion != "evaluada" or resultado.estado != "respaldado"
            or resultado.seleccion_temporal_pendiente):
        return None
    candidatos = [m for m in resultado.menciones if m.rol == "candidato" and m.sujeto == "paciente"]
    if any(m.polaridad != "afirmada" or not isinstance(m.valor, str) for m in candidatos):
        return None
    valores = {m.valor for m in candidatos}
    if len(valores) != 1:
        return None
    valor, = valores
    try:
        return _validate_value(regla, {"kind": "text", "value": valor}, solo_revision=True)
    except InvalidValue:
        return None


class AutomaticBase:
    """Copia privada de las entregas validadas y de la configuración fijada para una ejecución."""

    def __init__(self, documental: EntregaDocumental, clinical: SalidaClinica,
                 preparation: EntregaPreparacion, configuration: dict, fields: list[dict], *,
                 configuration_ref: str | None = None):
        self._documental = documental.model_copy(deep=True)
        self._clinical = clinical.model_copy(deep=True)
        self._configuration = deepcopy(configuration)
        self._field_ids = tuple(field.campo_id for field in preparation.campos)
        selection = frozenset(self._field_ids)
        self._preparation = rcp.verificar_preparacion(
            preparation, self._documental, self._clinical, self._configuration, field_ids=selection,
        )
        self._prepared = {f.campo_id: f for f in self._preparation.campos}
        dictionary = diccionario_rcp(self._configuration, field_ids=selection)
        self._rules = {rule.id: rule for rule in dictionary.fields if rule.id in selection}
        self._views = {field["campo_id"]: deepcopy(field) for field in fields}
        self._dictionary_ref = dictionary.dictionary_ref
        self._descriptions = {field["id"]: field.get("visibility") for field in self._configuration["fields"]
                              if self._preparation.version_esquema in ("1", "1.1", "1.2", "1.3")}
        self._originals = {field: self._original(field) for field in self.field_ids}
        self._validated = {field: self._validated_original(field) for field in self.field_ids}
        self._insufficient = {result.variable_id for result in self._clinical.resultados
                              if result.evaluacion == "definicion_insuficiente"}
        self._references = {
            field: tuple(dict.fromkeys(
                [ref for expression in (rule.visibility, rule.incorporation.expression if rule.incorporation else None)
                 if expression is not None for ref in _references(expression)]
                + ([(rule.omit_if_equal_to, None)] if rule.omit_if_equal_to is not None else [])
            ))
            for field, rule in self._rules.items()
        }
        self._cycle_edges = {
            (field, other) for field, refs in self._references.items() for other, _ in refs
            if self._depends_on(other, field)
        }
        effective = json.dumps([self._configuration, self.field_ids], sort_keys=True, ensure_ascii=False)
        self._configuration_ref = configuration_ref or f"sha256:{sha256(effective.encode()).hexdigest()}"

    @property
    def experimental(self) -> bool:
        return "clinical" in self._configuration

    @property
    def field_ids(self) -> tuple[str, ...]:
        return self._field_ids

    @property
    def configuration_ref(self) -> str:
        return self._configuration_ref

    @property
    def documental(self) -> EntregaDocumental:
        return self._documental.model_copy(deep=True)

    @property
    def clinical(self) -> SalidaClinica:
        return self._clinical.model_copy(deep=True)

    @property
    def preparation(self) -> EntregaPreparacion:
        return self._preparation.model_copy(deep=True)

    @property
    def configuration(self) -> dict:
        return deepcopy(self._configuration)

    def initial(self, execution_id: str) -> ReviewSnapshot:
        return ReviewSnapshot(execution_id)

    def _original(self, field_id: str) -> Value | None:
        field = self._prepared[field_id]
        rule = self._rules[field_id]
        if field.valor_preparado is None:
            if self.experimental and rule.review_only:
                return texto_clinico_revisable(rule, [
                    resultado for resultado in self._clinical.resultados if resultado.variable_id == rule.variable_id
                ])
            return None
        if rule.kind == "checkbox":
            states = ({str(option.codigo): option.estado for option in field.opciones}
                      if isinstance(field, ResultadoCampoV2) else self._views[field_id]["opciones"])
            return _checkbox({code: OPTION_STATES[state] for code, state in states.items()})
        kind = "code" if rule.kind in CATEGORICOS else rule.kind
        raw = str(field.valor_preparado)
        if kind == "number":
            raw = canonical_decimal(Decimal(raw))
        elif kind == "date_dmy":
            date = fecha_dmy(raw)
            raw = f"{date.day:02}/{date.month:02}/{date.year:04}"
        return Value(kind, raw)

    def _suggestion(self, field: str, origin: Origin):
        rule = self._rules[field]
        results = [r for r in self._clinical.resultados if r.variable_id == (rule.variable_id or field)]
        for suggestion in rcp.sugerencias_para_campo(
            rule, results, self._originals[field], self._views[field].get("opciones", {}),
        ):
            ref = suggestion["origen"]
            if (ref["resultado_id"], ref["mencion_id"]) == origin:
                return suggestion["valor"]
        raise InvalidValue("La sugerencia no es aplicable al campo de esta ejecución.")

    def _confirm_suggestion(self, field: str, origins: tuple[Origin, ...], previous: Decision | None):
        rule = self._rules[field]
        if previous is not None and previous.kind != "confirm_suggestion":
            raise InvalidCommand("Deshaz la decisión vigente antes de confirmar una sugerencia.")
        origins = tuple(dict.fromkeys(origins))
        if rule.kind != "checkbox":
            values = {self._suggestion(field, origin) for origin in origins}
            if len(values) != 1:
                raise InvalidCommand("Selecciona una sola opción para este campo.")
            raw, = values
            kind = "code" if rule.kind in CATEGORICOS else rule.kind
            raw = canonical_decimal(Decimal(str(raw))) if kind == "number" else str(raw)
            return _validate_value(rule, {"kind": kind, "value": raw},
                                   solo_revision=self.experimental and rule.review_only), origins

        options = dict.fromkeys(rule.options, "sin_determinar")
        for item in origins:
            options[str(self._suggestion(field, item))] = "si"
        return _validate_value(rule, {"kind": "checkbox", "options": options}), origins

    def _accept_value(self, field_id: str, original: Value) -> Value:
        field = self._prepared[field_id]
        rule = self._rules[field_id]
        if self.experimental and rule.review_only and rule.kind == "text":
            return _validate_value(rule, original.to_json(), solo_revision=True)
        if field.estado_preparacion != "validado":
            raise InvalidValue("La propuesta automática no está validada.")
        absence = rule.absence
        return _validate_value(rule, original.to_json(), automatic_absence=bool(
            absence and field.correspondencia_ref == absence.rule_ref
            and field.origenes and all(origin.mencion_id is None for origin in field.origenes)
        ))

    def _validated_original(self, field: str) -> Value | None:
        original = self._originals[field]
        if original is None:
            return None
        try:
            return self._accept_value(field, original)
        except InvalidValue:
            return None

    def _depends_on(self, start: str, target: str) -> bool:
        remaining = [start]
        seen = set()
        while remaining:
            field = remaining.pop()
            if field == target:
                return True
            if field not in seen:
                seen.add(field)
                remaining.extend(dep for dep, _ in self._references.get(field, ()))
        return False

    def _effective(self, decisions: dict[str, Decision], invalidations: dict[str, Invalidation]) -> tuple[dict, dict]:
        effective = {
            field: ((None, "desconocida") if field in invalidations else
                    (decisions[field].value, "humana" if decisions[field].kind in ("correct", "confirm_suggestion") else "automatica")
                    if field in decisions else (self._validated[field], "automatica"))
            for field in self.field_ids
        }

        omissions = {}
        for field, rule in self._rules.items():
            value, _ = effective[field]
            if rule.omit_if_equal_to is None or value is None:
                continue
            antecedent, _ = self._operand(effective, (rule.omit_if_equal_to, None))
            reason = rcp.motivo_omision_literal(value.data, antecedent)
            if reason is not None:
                effective[field] = (None, "desconocida")
                omissions[field] = reason
        return effective, omissions

    def _operand(self, effective: dict, ref: OperandRef) -> tuple[str | None, str]:
        field, option = ref
        if field in self._rules and self._rules[field].review_only:
            return None, "desconocida"
        value, source = effective.get(field, (None, "desconocida"))
        if value is not None:
            if value.kind == "checkbox" and option is not None:
                state = dict(value.data).get(option)
                if state in ("si", "no"):
                    return state, source
            if value.kind != "checkbox" and option is None:
                return value.data, source
        return None, "desconocida"

    def _invalidate(self, review: ReviewSnapshot, decisions: dict[str, Decision],
                    invalidations: dict[str, Invalidation], cause: str, version: int) -> tuple[str, ...]:
        previous, _ = self._effective(
            {decision.field_id: decision for decision in review.decisions},
            {item.previous_decision.field_id: item for item in review.invalidations},
        )
        invalidated = set()
        while True:
            current, _ = self._effective(decisions, invalidations)
            affected = [field for field, decision in decisions.items()
                        if field != cause and decision.value is not None
                        and any(self._operand(previous, ref)[0] != self._operand(current, ref)[0]
                                for ref in self._references[field] if (field, ref[0]) not in self._cycle_edges)]
            if not affected:
                return tuple(field for field in self.field_ids if field in invalidated)
            for field in affected:
                invalidations[field] = Invalidation(version, cause, decisions.pop(field))
            invalidated.update(affected)
            previous = current

    def _condition(self, field: str, rule_ref: str, expression: str, effective: dict) -> dict:
        refs = _references(expression)
        operands = []
        values = {}
        for ref in refs:
            other, option = ref
            cyclic = (field, other) in self._cycle_edges
            value, source = (None, "desconocida") if cyclic else self._operand(effective, ref)
            operands.append({"fieldId": other, "optionCode": option, "value": value, "source": source})
            if other in self._rules and other not in values:
                kind = self._rules[other].kind
                active_value, _ = effective[other]
                if self._rules[other].review_only:
                    active_value = None
                raw = active_value.data if active_value is not None else None
                if kind == "checkbox" and raw is not None:
                    raw = {code: OPTION_OPERANDS[state] for code, state in raw}
                values[other] = ValorCampo(other, kind, raw)
        if any((field, other) in self._cycle_edges for other, _ in refs):
            state, reason = "no_evaluable", "La condición contiene una referencia circular."
        else:
            evaluated = evaluar_condicion_v2_0(expression, values)
            state, reason = evaluated.estado.value, evaluated.motivo
        return {"ruleRef": rule_ref, "expression": expression, "state": state,
                "reason": reason, "operands": operands}

    def _review_field(self, field: str, effective: dict, decision: Decision | None,
                      invalidation: Invalidation | None, omission: str | None) -> dict:
        rule = self._rules[field]
        value, _ = effective[field]
        options = tuple(state for _, state in value.data) if value and value.kind == "checkbox" else ()
        has_value = value is not None and (not options or any(state != "sin_determinar" for state in options))
        validation = "validado" if has_value else "sin_valor"
        if omission is None and decision is None and invalidation is None and value is None and (
            self._originals[field] is not None or self._prepared[field].estado_preparacion == "incompatible"
        ):
            validation = "incompatible"
        visibility = {"state": "sin_condicion", "description": self._descriptions.get(field), "condition": None}
        if rule.visibility is not None:
            condition = self._condition(field, rule.visibility_ref or rule.visibility or field, rule.visibility, effective)
            visibility.update(state=APLICABILIDAD_VISIBILIDAD[condition["state"]], condition=condition)
        incorporation = {"state": "pendiente", "ruleRef": None, "additionalRule": "ausente", "allowPartial": False,
                         "reason": "Falta una regla de incorporación explícita.", "condition": None}
        configured = rule.incorporation
        if configured is not None and not self.experimental:
            condition = None
            if configured.additional_rule == "no_aplica":
                state, reason = "cumplida", "No aplica una regla adicional."
            else:
                condition = self._condition(field, configured.rule_ref, configured.expression, effective)
                state = condition["state"]
                reason = {"cumplida": "La regla explícita se cumple.",
                          "incumplida": "La regla explícita se incumple.",
                          "no_evaluable": "La regla explícita no se puede evaluar."}[state]
            correspondence = (rule.rule_ref or
                              (self._prepared[field].correspondencia_ref if decision is None or decision.kind == "accept"
                               else None))
            usable = (has_value and rule.variable_id is not None and correspondence is not None
                      and rule.variable_id not in self._insufficient)
            outcome, impediment = rcp.estado_incorporacion(
                state, usable, "sin_determinar" in options, configured.allow_partial,
            )
            incorporation.update(state=outcome, ruleRef=configured.rule_ref, additionalRule=configured.additional_rule,
                                 allowPartial=configured.allow_partial, reason=impediment or reason, condition=condition)
        if omission is not None and incorporation["state"] == "pendiente":
            incorporation["reason"] = omission
        return {
            "fieldId": field, "state": REVIEW_STATES[decision.kind] if decision else "pending",
            "validation": validation, "visibility": visibility, "incorporation": incorporation,
            "invalidation": {"atVersion": invalidation.at_version, "causedByFieldId": invalidation.caused_by_field_id,
                             "previousDecision": self._decision_json(invalidation.previous_decision)}
            if invalidation else None,
        }

    def _decision_json(self, decision: Decision) -> dict:
        value = decision.value
        display = None
        rule = self._rules[decision.field_id]
        if value is not None:
            if value.kind == "checkbox":
                display = " · ".join(f"{rule.options[code]}: {OPTION_LABELS[state]}" for code, state in value.data)
            elif value.kind == "code":
                display = rule.options[value.data]
            else:
                display = value.data
        return {
            "fieldId": decision.field_id, "kind": decision.kind,
            "originalValue": decision.original_value.to_json() if decision.original_value else None,
            "value": value.to_json() if value else None, "displayValue": display,
            "originalOrigins": _origins_json(decision.original_origins), "source": decision.source,
            "actor": decision.actor, "decidedAt": decision.decided_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "version": decision.version,
            **({"suggestionOrigins": _origins_json(decision.suggestion_origins)} if decision.suggestion_origins else {}),
        }

    def _assignment(self, decision: Decision, rule_ref: str) -> dict:
        automatic = decision.kind == "accept"
        value = decision.value
        assignment = {"fieldId": decision.field_id, "decisionVersion": decision.version, "ruleRef": rule_ref,
                      "source": "automatica_aceptada" if automatic else "humana"}
        if value.kind != "checkbox":
            return {**assignment, "kind": "scalar", "value": value.to_json(),
                    "origins": _origins_json(decision.original_origins if automatic else decision.suggestion_origins)}
        original = decision.original_value
        original_states = dict(original.data) if original and original.kind == "checkbox" else {}
        per_option = {
            str(option.codigo): _origins(option)
            for option in getattr(self._prepared[decision.field_id], "opciones", ())
            if original_states.get(str(option.codigo)) == dict(value.data).get(str(option.codigo))
        }
        if not per_option and original_states:
            for origin in decision.original_origins:
                for result in self._clinical.resultados:
                    if result.id != origin[0]:
                        continue
                    for mention in result.menciones:
                        if mention.id != origin[1]:
                            continue
                        try:
                            code = str(rcp._codigo(self._rules[decision.field_id], mention))
                        except ValueError:
                            continue
                        if code in original_states and original_states[code] == dict(value.data).get(code):
                            per_option[code] = (*per_option.get(code, ()), origin)
        for origin in decision.suggestion_origins:
            code = str(self._suggestion(decision.field_id, origin))
            per_option[code] = (*per_option.get(code, ()), origin)
        return {**assignment, "kind": "checkbox", "options": [
            {"optionCode": code, "value": int(state == "si"), "origins": _origins_json(per_option.get(code, ()))}
            for code, state in value.data if state != "sin_determinar"
        ]}

    def _reviewed_set(self, review: ReviewSnapshot, fields: list[dict]) -> ReviewedSet:
        incorporation = {field["fieldId"]: field["incorporation"] for field in fields}
        assignments = tuple(
            self._assignment(decision, incorporation[decision.field_id]["ruleRef"])
            for decision in review.decisions
            if not isinstance(self._documental, EntradaColeccion) and decision.value is not None and incorporation[decision.field_id]["state"] == "proponible"
        )
        return ReviewedSet(review.execution_id, review.version, self._documental.id, self.configuration_ref,
                           self._dictionary_ref, self._preparation.version_esquema, assignments)

    def _review_fields(self, review: ReviewSnapshot) -> list[dict]:
        decisions = {decision.field_id: decision for decision in review.decisions}
        invalidations = {item.previous_decision.field_id: item for item in review.invalidations}
        effective, omissions = self._effective(decisions, invalidations)
        return [self._review_field(field, effective, decisions.get(field), invalidations.get(field), omissions.get(field))
                for field in self.field_ids]

    def reviewed_set(self, review: ReviewSnapshot) -> ReviewedSet:
        return self._reviewed_set(review, self._review_fields(review))

    def research_fields(self, review: ReviewSnapshot):
        """Proyecta los valores efectivos con decisión humana y sin datos de evidencia."""
        decisions = {decision.field_id: decision for decision in review.decisions}
        invalidations = {item.previous_decision.field_id: item for item in review.invalidations}
        effective, omissions = self._effective(decisions, invalidations)
        for field in self.field_ids:
            decision = decisions.get(field)
            rule = self._rules[field]
            if field in invalidations:
                state = "invalidated"
            elif decision is None:
                state = "pending"
            else:
                state = "omitted" if field in omissions else REVIEW_STATES[decision.kind]
            value = effective[field][0] if decision is not None else None
            yield field, value, state, self._views[field]["estado_clinico"], rule.review_only, rule.options

    def snapshot_json(self, review: ReviewSnapshot) -> dict:
        fields = self._review_fields(review)
        return {
            "schemaVersion": "1.3" if self._preparation.version_esquema in ("1.3", "2.3") else
            "1.2" if isinstance(self._documental, EntradaColeccion) else "1.1" if isinstance(self._documental, EntradaTexto) else "1.0",
            "executionId": review.execution_id, "version": review.version,
            "decisions": [self._decision_json(decision) for decision in review.decisions],
            "fields": fields, "reviewedSet": self._reviewed_set(review, fields).to_json(),
        }

    def apply(self, review: ReviewSnapshot, command: Command, *, actor: str,
              now: datetime) -> ReviewOperation:
        if command.expected_version != review.version:
            raise VersionConflict(review.version)
        field_id, kind = command.field_id, command.kind
        if field_id not in self._rules:
            raise InvalidCommand("El campo no pertenece a la selección de esta ejecución.")
        decisions = {decision.field_id: decision for decision in review.decisions}
        invalidations = {item.previous_decision.field_id: item for item in review.invalidations}
        invalidation = invalidations.pop(field_id, None)
        previous = decisions.get(field_id)
        version = review.version + 1
        if kind == "undo":
            if previous is None and invalidation is None:
                return ReviewOperation(False, review)
            decisions.pop(field_id, None)
        else:
            original = self._originals[field_id]
            value = None
            suggestion_origins = ()
            if kind == "confirm_suggestion":
                if command.value is not None or bool(command.suggestion_origins) == (command.suggestion_origin is not None):
                    raise InvalidCommand("Identifica las sugerencias seleccionadas.")
                origins = command.suggestion_origins
                if command.suggestion_origin is not None:
                    # Conserva el comportamiento incremental de clientes anteriores.
                    prior = previous.suggestion_origins if previous and self._rules[field_id].kind == "checkbox" else ()
                    origins = (*prior, command.suggestion_origin)
                value, suggestion_origins = self._confirm_suggestion(field_id, origins, previous)
            elif kind == "accept":
                if original is None:
                    kind = "leave_empty"
                else:
                    value = self._accept_value(field_id, original)
            elif kind == "correct":
                value = _validate_value(self._rules[field_id], command.value, solo_revision=self.experimental and self._rules[field_id].review_only)
                suggestion_origins = tuple(dict.fromkeys(command.suggestion_origins))
                for origin in suggestion_origins:
                    suggested = self._suggestion(field_id, origin)
                    matches = (dict(value.data).get(str(suggested)) == "si" if value.kind == "checkbox"
                               else value.kind == "code" and value.data == str(suggested))
                    if not matches:
                        raise InvalidValue("La sugerencia no coincide con el valor confirmado.")
            elif kind not in ("reject", "leave_empty"):
                raise InvalidCommand("El comando no es válido.")
            if previous is not None and (previous.kind, previous.value, previous.suggestion_origins) == (kind, value, suggestion_origins):
                return ReviewOperation(False, review)
            origins = _origins(self._prepared[field_id])
            decisions[field_id] = Decision(
                field_id, kind, original, value, origins, actor, now, version,
                suggestion_origins=suggestion_origins,
            )
        affected = self._invalidate(review, decisions, invalidations, field_id, version)
        return ReviewOperation(True, ReviewSnapshot(
            review.execution_id, version, tuple(decisions[f] for f in self.field_ids if f in decisions),
            tuple(invalidations[f] for f in self.field_ids if f in invalidations),
        ), affected)
