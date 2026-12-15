"""Protocolo de vista previa y descarga del CSV en la ejecución local."""

import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field, StrictBool, StrictInt, StringConstraints, TypeAdapter

from .execution import CsvPreview, CsvPreviewRef
from .presentation import ErrorResponse, ReviewConflictIssue
from .review_requests import InvalidMediaType, parse_json_model, read_command_body
from .uploads import UploadSizeError
from ..contracts.documental import Modelo
from ..csv_export import (
    FORMAT_ID, PENDING_IMPORT, ExportBlocked, SyntheticFormat, assignment_cells, render_csv, render_research_csv,
)

MESSAGES = {
    "text_review_only": "Las ejecuciones de texto pegado solo están disponibles para revisión.",
    "empty_reviewed_set": "La revisión vigente no contiene asignaciones proponibles aprobadas.",
    "csv_experimental": "La revisión experimental carece de destino CSV autorizado.",
    "csv_not_configured": "No hay un destino CSV sintético configurado.",
    "invalid_export_context": "Completa y verifica la identidad, el contexto y la operación para el destino.",
    "unsafe_csv_value": "El formato sintético no puede representar con seguridad una de las celdas.",
    "unmapped_csv_assignment": "El formato sintético no tiene una columna para una de las asignaciones.",
}


class ResearchPreviewInput(Modelo):
    expectedVersion: Annotated[StrictInt, Field(ge=0, le=2**53 - 1)]


class PreviewInput(ResearchPreviewInput):
    operation: Literal["actualizacion", "alta"]
    context: dict[str, Annotated[str, StringConstraints(max_length=256)]]
    identityConfirmed: StrictBool


class DownloadInput(Modelo):
    previewId: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{32}$")]


_PREVIEW = TypeAdapter(PreviewInput)
_RESEARCH_PREVIEW = TypeAdapter(ResearchPreviewInput)
_DOWNLOAD = TypeAdapter(DownloadInput)


def csv_routes(authorized, review_execution, problem, format: SyntheticFormat | None):
    router = APIRouter(prefix="/api/executions/{run_id}",
                       responses={code: {"model": ErrorResponse} for code in (401, 404, 409, 413, 415, 422)})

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
            raise problem(415, "unsupported_csv_media_type", "Envía la solicitud como application/json.") from None
        except (ValueError, RecursionError):
            raise problem(422, "invalid_csv_command", "La solicitud CSV no cumple el esquema.") from None

    def require_version(current, expected):
        if current != expected:
            issue = ReviewConflictIssue(message="La revisión ha cambiado.", currentVersion=current)
            raise HTTPException(409, detail=issue.model_dump())

    def require_preview(prepared, current_version, preview_id):
        if prepared is None or prepared.version != current_version or prepared.id != preview_id:
            raise problem(409, "csv_preview_conflict", "La vista previa ha cambiado. Prepara una nueva.")

    def research_content(execution):
        try:
            return render_research_csv(execution.automatic, execution.review)
        except ExportBlocked as error:
            raise problem(422, error.code, "No se puede representar con seguridad una de las celdas.") from None

    @router.post("/research-csv/preview")
    async def research_preview(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        review_execution(request, token, run_id)
        command = await read_input(request, _RESEARCH_PREVIEW)
        execution, _ = review_execution(request, token, run_id)
        version = execution.review.version
        require_version(version, command.expectedVersion)
        if not version:
            raise problem(409, "review_required", "Registra una decisión de revisión para preparar el CSV.")
        content = research_content(execution)
        prepared = CsvPreviewRef(secrets.token_urlsafe(24), version)
        execution.research_csv_preview = prepared
        return {"previewId": prepared.id, "version": version, "csv": content.decode("utf-8")}

    @router.post("/research-csv/download", response_class=Response, responses={
        200: {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}},
    })
    async def research_download(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        review_execution(request, token, run_id)
        command = await read_input(request, _DOWNLOAD)
        execution, _ = review_execution(request, token, run_id)
        require_preview(execution.research_csv_preview, execution.review.version, command.previewId)
        return Response(research_content(execution), media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="cu04-investigacion.csv"',
        })

    @router.get("/csv")
    async def status(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        execution, _ = review_execution(request, token, run_id)
        reviewed = execution.automatic.reviewed_set(execution.review)
        reason = None
        if execution.contains_text:
            reason = "text_review_only"
        elif execution.automatic.experimental:
            reason = "csv_experimental"
        elif not reviewed.assignments:
            reason = "empty_reviewed_set"
        elif format is None:
            reason = "csv_not_configured"
        else:
            try:
                assignment_cells(reviewed, format)
            except ExportBlocked as error:
                reason = error.code
        return {
            "available": reason is None, "reason": reason, "message": MESSAGES.get(reason),
            "version": reviewed.review_version,
            "format": FORMAT_ID if format else None, "destination": format.destination if format else None,
            "operations": list(format.operations) if format else [],
            "contextFields": [{"key": key, "column": column} for key, column in format.context_columns] if format else [],
        }

    @router.post("/csv/preview")
    async def preview(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        destination_execution(request, token, run_id)
        command = await read_input(request, _PREVIEW)
        execution, _ = destination_execution(request, token, run_id)
        reviewed = execution.automatic.reviewed_set(execution.review)
        require_version(reviewed.review_version, command.expectedVersion)
        # Una nueva solicitud de contexto sustituye la vista anterior, aunque quede bloqueada.
        execution.csv_preview = None
        if execution.automatic.experimental:
            raise problem(409, "csv_experimental", MESSAGES["csv_experimental"])
        if not reviewed.assignments:
            raise problem(409, "empty_reviewed_set", MESSAGES["empty_reviewed_set"])
        if format is None:
            raise problem(409, "csv_not_configured", MESSAGES["csv_not_configured"])
        try:
            content = render_csv(reviewed, format, operation=command.operation,
                                 context=command.context, identity_confirmed=command.identityConfirmed)
        except ExportBlocked as error:
            raise problem(422, error.code, MESSAGES[error.code]) from None
        prepared = CsvPreview(secrets.token_urlsafe(24), reviewed.review_version, command.operation, content)
        execution.csv_preview = prepared
        return {"previewId": prepared.id, "version": prepared.version, "operation": prepared.operation,
                "destination": format.destination, "format": FORMAT_ID, "csv": content.decode("utf-8")}

    @router.post("/csv/download", response_class=Response, responses={
        200: {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}},
    })
    async def download(request: Request, run_id: str, token: Annotated[str, Depends(authorized)]):
        destination_execution(request, token, run_id)
        command = await read_input(request, _DOWNLOAD)
        execution, _ = destination_execution(request, token, run_id)
        if execution.automatic.experimental:
            raise problem(409, "csv_experimental", MESSAGES["csv_experimental"])
        prepared = execution.csv_preview
        require_preview(prepared, execution.review.version, command.previewId)
        return Response(prepared.content, media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="cu04-sintetico.csv"',
            "X-CU04-CSV-Status": PENDING_IMPORT,
        })

    return router
