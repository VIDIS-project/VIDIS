"""Protocolo local de incorporación REDCap con transporte sintético."""

import asyncio
from dataclasses import asdict, replace
from functools import partial
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, StrictBool, StrictInt, StringConstraints, TypeAdapter

from .presentation import ErrorResponse, ReviewConflictIssue
from .redcap_config import SyntheticRedcapConfig, context_values
from .review_requests import InvalidMediaType, parse_json_model, read_command_body
from .uploads import UploadSizeError
from ..contracts.documental import Modelo
from ..incorporacion import CreateSource, Operation, UpdateSource

MESSAGES = {
    "text_review_only": "Las ejecuciones de texto pegado solo están disponibles para revisión.",
    "redcap_not_configured": "La incorporación REDCap sintética no está configurada.",
    "redcap_incompatible_review": "El destino exige una ejecución sintética con configuración RCP 2.0 compatible.",
    "empty_reviewed_set": "La revisión vigente no contiene asignaciones proponibles aprobadas.",
    "identity_unverified": "Comprueba la identidad y el contexto con el registro sintético de destino.",
    "invalid_row_context": "El contexto no corresponde a una única fila del proyecto.",
    "record_unconfirmed": "No se pudo comprobar la existencia de la fila.",
    "ambiguous_record": "La lectura devolvió más de una coincidencia para la fila.",
    "metadata_changed": "El esquema del proyecto ha cambiado. Revalida el destino.",
    "overwrite_blocked": "Hay valores previos cuya sustitución no está autorizada.",
    "not_authorized": "La sesión carece de autorización para esta operación.",
    "source_changed": "La revisión, identidad, contexto o permiso ha cambiado. Prepara otra vista previa.",
    "diff_changed": "Los valores remotos han cambiado. Prepara otra vista previa.",
    "preview_superseded": "Ya se preparó otra vista previa.",
    "confirmation_changed": "La versión de la confirmación ha cambiado.",
    "conflict_confirmation_required": "Confirma exactamente las sustituciones mostradas.",
    "unresolved_update": "Hay un envío incierto para esta fila. Debe reconciliarse por lectura.",
    "update_in_progress": "Hay una actualización en curso para esta fila.",
    "remote_value_unknown": "No se pudo leer o interpretar uno de los valores remotos.",
    "verification_mismatch": "Los valores leídos difieren de los valores confirmados.",
    "write_rejected": "El transporte sintético rechazó el envío sin aplicarlo.",
    "write_unconfirmed": "No se pudo confirmar el envío. Reconcílialo por lectura.",
    "verification_unavailable": "No se pudo verificar el resultado por lectura.",
    "verification_inconclusive": "La lectura todavía no permite resolver el envío.",
    "creation_not_configured": "El destino carece de una configuración sintética de alta.",
    "invalid_creation_id": "El identificador no cumple la estrategia configurada para el alta.",
    "creation_minimum_missing": "Faltan asignaciones aprobadas para completar los campos mínimos del alta.",
    "duplicate_identity": "La identidad ya existe en el destino. El alta se ha bloqueado.",
    "ambiguous_identity": "La búsqueda de identidad devolvió más de una coincidencia.",
    "creation_id_conflict": "El identificador solicitado ya está en uso.",
    "creation_lookup_inconclusive": "El destino aún no permite descartar un alta para esta identidad o registro.",
    "unresolved_creation": "Hay un alta incierta para esta identidad. Debe reconciliarse por lectura.",
    "creation_in_progress": "Hay un alta en curso para esta identidad.",
    "remote_access_denied": "El transporte rechazó la lectura por falta de permiso.",
}
_DEFAULT = "La operación REDCap no se pudo completar."
Version = Annotated[StrictInt, Field(ge=0, le=2**53 - 1)]
ContextValue = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class PrepareInput(Modelo):
    expectedVersion: Version
    context: dict[str, ContextValue]
    identityConfirmed: StrictBool
    operation: Literal["alta", "actualizacion"] = "actualizacion"


class ConfirmInput(Modelo):
    version: Version
    conflicts: Annotated[list[ContextValue], Field(max_length=1000)]


_PREPARE = TypeAdapter(PrepareInput)
_CONFIRM = TypeAdapter(ConfirmInput)


def _serialize(operation: Operation) -> dict:
    preview = operation.preview
    return {
        "id": operation.id, "version": operation.version, "reviewVersion": operation.review_version,
        "context": {
            key: value for key, value in context_values(operation.context).items() if value
        } if operation.context else None,
        "operation": operation.kind, "destination": operation.destination.project if operation.destination else None,
        "recordId": operation.record_id, "payload": dict(preview.payload) if preview.payload else None,
        "state": preview.state, "checking": operation.checking, "code": preview.code,
        "message": MESSAGES.get(preview.code, _DEFAULT) if preview.code else None,
        "diff": [{"column": item.column, "kind": item.kind, "previous": item.previous,
                  "proposed": item.proposed} for item in preview.diff],
        "exclusions": [{"fieldId": item.field_id, "optionCode": item.option, "reason": item.reason}
                       for item in preview.exclusions],
        "observations": [asdict(item) for item in operation.observations],
        "preparedAt": operation.prepared_at, "dispatchAt": operation.dispatch_at, "finishedAt": operation.finished_at,
    }


def redcap_routes(authorized, review_execution, problem, config: SyntheticRedcapConfig | None):
    router = APIRouter(prefix="/api/executions/{run_id}/redcap",
                       responses={code: {"model": ErrorResponse} for code in (401, 404, 409, 413, 415, 422)})

    def unavailable(execution, reviewed):
        if execution.contains_text:
            return "text_review_only"
        if config is None:
            return "redcap_not_configured"
        if (execution.automatic.experimental or not execution.synthetic_example or reviewed.preparation_version != "2.0"
                or reviewed.dictionary_ref != config.dictionary_ref):
            return "redcap_incompatible_review"
        if not reviewed.assignments:
            return "empty_reviewed_set"
        return None

    def destination_execution(request, token, run_id):
        execution, session = review_execution(request, token, run_id)
        if execution.contains_text:
            raise problem(409, "text_review_only", MESSAGES["text_review_only"])
        return execution, session

    async def read_input(request: Request, adapter: TypeAdapter):
        try:
            return parse_json_model(await read_command_body(request), adapter)
        except UploadSizeError:
            raise problem(413, "invalid_size", "El cuerpo no cumple el límite de tamaño.") from None
        except InvalidMediaType:
            raise problem(415, "unsupported_redcap_media_type", "Envía la solicitud como application/json.") from None
        except (ValueError, RecursionError):
            raise problem(422, "invalid_redcap_command", "La solicitud REDCap no cumple el esquema.") from None

    async def perform(request, fn, *args, **kwargs):
        return await asyncio.get_running_loop().run_in_executor(
            request.app.state.redcap_worker, partial(fn, *args, **kwargs),
        )

    def sync_permission(execution, session):
        source = execution.redcap_source
        if source is not None and source.context is not None:
            allowed = config.permits(source)
            if allowed != source.authorized:
                execution.redcap_source = replace(source, authorized=allowed)
                session.redcap.publish(execution.redcap_source)

    def own_operation(session, run_id, operation_id):
        operation = session.redcap.get(operation_id) if session.redcap else None
        if not operation or operation.execution_id != run_id:
            raise problem(404, "not_found", "El recurso solicitado no está disponible.")
        return operation

    def result(operation: Operation):
        if operation.preview.code in ("confirmation_changed", "conflict_confirmation_required") and not operation.id:
            code = operation.preview.code
            raise problem(409, code, MESSAGES[code])
        return _serialize(operation)

    @router.get("")
    async def status(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        execution, session = review_execution(request, token, run_id)
        reviewed = execution.automatic.reviewed_set(execution.review)
        reason = unavailable(execution, reviewed)
        sync_permission(execution, session)
        update_available = reason is None and any(config.authorized(session.actor, item) for item in config.contexts)
        creation = config.creation if config and reason is None else None
        if reason is None and not update_available and creation is None:
            reason = "not_authorized"
        return {
            "available": reason is None, "version": reviewed.review_version,
            "reason": reason, "message": MESSAGES.get(reason),
            "destination": config.destination.project if config else None,
            "contextFields": config.context_fields() if config else [],
            "updateAvailable": update_available,
            "creation": {"idStrategy": "auto" if creation.auto_number else "explicit",
                         "event": creation.event} if creation else None,
            "operations": [_serialize(item) for item in session.redcap.recoverable(run_id)] if session.redcap else [],
        }

    @router.post("/preview")
    async def prepare(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        destination_execution(request, token, run_id)
        command = await read_input(request, _PREPARE)
        execution, session = destination_execution(request, token, run_id)
        reviewed = execution.automatic.reviewed_set(execution.review)
        if command.expectedVersion != reviewed.review_version:
            issue = ReviewConflictIssue(message="La revisión ha cambiado.", currentVersion=reviewed.review_version)
            raise HTTPException(409, detail=issue.model_dump())
        reason = unavailable(execution, reviewed)
        if reason:
            raise problem(409, reason, MESSAGES[reason])
        creating = command.operation == "alta"
        if creating and config.creation is None:
            raise problem(409, "creation_not_configured", MESSAGES["creation_not_configured"])
        context = (config.resolve_creation if creating else config.resolve)(command.context, command.identityConfirmed)
        values = dict(
            execution_id=run_id, actor=session.actor, snapshot=execution.automatic.snapshot_json(execution.review),
            configuration=execution.automatic.configuration, destination=config.destination, context=context,
            identity_verified=context is not None, authorized=True, expected_metadata=config.metadata,
            configuration_ref=execution.automatic.configuration_ref,
        )
        if creating:
            source = CreateSource(**values, policy=config.creation, identity=command.context.get("identity", ""))
        else:
            source = UpdateSource(**values, overwrite_fields=dict(config.overwrite).get(context, frozenset()))
        execution.redcap_source = replace(source, authorized=context is None or config.permits(source))
        generation = session.redcap.publish(execution.redcap_source)
        operation = await perform(request, session.redcap.prepare, generation)
        destination_execution(request, token, run_id)
        return result(operation if operation.id else replace(operation, kind=command.operation))

    @router.get("/operations/{operation_id}")
    async def get_operation(request: Request, run_id: str, operation_id: str,
                            token: Annotated[str, Depends(authorized)]):
        _, session = destination_execution(request, token, run_id)
        return _serialize(own_operation(session, run_id, operation_id))

    @router.post("/operations/{operation_id}/confirm")
    async def confirm(request: Request, run_id: str, operation_id: str,
                      token: Annotated[str, Depends(authorized)]):
        _, session = destination_execution(request, token, run_id)
        own_operation(session, run_id, operation_id)
        command = await read_input(request, _CONFIRM)
        if len(set(command.conflicts)) != len(command.conflicts):
            raise problem(422, "invalid_redcap_command", "Cada sustitución debe confirmarse una única vez.")
        execution, session = destination_execution(request, token, run_id)
        sync_permission(execution, session)
        operation = await perform(request, session.redcap.confirm, operation_id, command.version,
                                            conflicts=frozenset(command.conflicts))
        destination_execution(request, token, run_id)
        return result(operation)

    @router.post("/operations/{operation_id}/reconcile")
    async def reconcile(request: Request, run_id: str, operation_id: str,
                        token: Annotated[str, Depends(authorized)]):
        _, session = destination_execution(request, token, run_id)
        own_operation(session, run_id, operation_id)
        if request.headers.getlist("content-length") not in ([], ["0"]) or "transfer-encoding" in request.headers:
            raise problem(422, "invalid_redcap_command", "La reconciliación requiere un cuerpo vacío.")
        operation = await perform(request, session.redcap.reconcile, operation_id)
        destination_execution(request, token, run_id)
        return result(operation)

    return router
