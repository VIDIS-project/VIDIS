"""API de presentación del piloto local."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import TypeAdapter, ValidationError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException
from starlette.requests import ClientDisconnect

from .csv_routes import csv_routes
from .redcap_config import SyntheticRedcapConfig
from .redcap_routes import redcap_routes
from .credential_store import CredentialStore, NativeCredentialStore
from .execution import CONFIG, EXAMPLES, LocalExecutions, load_fixtures
from .temporaries import default_root, private_root
from .presentation import (
    catalog_groups,
    COMPLETED, ErrorResponse, ExecutionResult, ExecutionStatus, Issue, Presentation, ReviewConflictIssue,
    ReviewConflictResponse, Selection, SessionInfo,
    CollectionCapability, CollectionPresentation, CollectionResult, CollectionSelection, OriginalCollectionText,
    OriginalText, StartExecution, TextCapability, TextExecutionResult, TextPresentation, TextSelection,
)
from .settings import (
    Credentials, CredentialConflict, CredentialStoreUnavailable, PreferenceFile, PreferencesUnavailable, default_settings_root,
)
from .review_requests import InvalidMediaType, parse_command, parse_json_model, read_command_body
from .settings_routes import settings_routes
from .uploads import MAX_BODY_BYTES, MAX_FILES, MAX_NOTES, MAX_TOTAL_BYTES, UPLOAD_TIMEOUT, CollectionMultipart, MemoryMultipart, UploadSizeError, bounded_body, validate_files
from ..definiciones_asistidas import PerfilAsistido
from ..adaptador_llm import LimitesLLM
from ..config import load_config
from ..csv_export import SyntheticFormat
from ..ollama import ClienteOllama, ErrorOllama, TransporteOllama
from ..revision import InvalidCommand, InvalidValue, VersionConflict

HOSTS = {"127.0.0.1:8000", "127.0.0.1:5173"}
_TEXT_SELECTION = TypeAdapter(TextSelection)
_COLLECTION_SELECTION = TypeAdapter(CollectionSelection)
DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail=Issue(code=code, message=message).model_dump())


def selection_issue(error: RequestValidationError | ValidationError) -> Issue:
    fields = {tuple(issue["loc"])[-1] for issue in error.errors() if issue["loc"]}
    if "singlePatient" in fields:
        return Issue(code="single_patient_required", message="Confirma que los PDF corresponden a un único paciente.")
    if "exampleId" in fields:
        return Issue(code="unknown_example", message="Selecciona uno de los dos PDF digitales del piloto.")
    if any("fieldIds" in item["loc"] for item in error.errors()):
        return Issue(code="invalid_fields", message="Selecciona al menos una variable habilitada, sin duplicados.")
    return Issue(code="invalid_input", message="La entrada no cumple el contrato del piloto.")


def create_app(*, temp_root: Path | None = None, clock=time.monotonic, dist: Path = DIST,
               settings_root: Path | None = None, credential_store: CredentialStore | None = None,
               ollama_transport: TransporteOllama | None = None,
               limites_ollama: LimitesLLM = LimitesLLM(), retencion_ollama_segundos: int = 300,
               csv_format: SyntheticFormat | None = None,
               redcap_config: SyntheticRedcapConfig | None = None,
               upload_lots: Path | None = None, text_limit: int = 8000,
               text_body_limit: int = 256 * 1024, ollama_asistida: bool = True,
               perfil_asistido: PerfilAsistido = "v2",
               collection_demo: bool = False, collection_local: bool = False, collection_note_limit: int = 8000,
               collection_total_limit: int = 8000) -> FastAPI:
    max_selection_bytes = 128 * (64 * 12 + 3) + 1024
    if (type(text_limit) is not int or text_limit < 1 or type(text_body_limit) is not int
            or text_body_limit < 12 * text_limit + max_selection_bytes):
        raise ValueError("Límites de admisión textual incompatibles")
    if collection_demo and (ollama_transport is None or not ollama_asistida):
        raise ValueError("La demostración de colecciones requiere transporte asistido inyectado")
    if collection_local and (collection_demo or ollama_transport is not None or not ollama_asistida):
        raise ValueError("La colección local requiere el cliente Ollama local y el intercambio asistido")
    collection_enabled = collection_demo or collection_local
    if any(type(n) is not int or n < 1 for n in (collection_note_limit, collection_total_limit)):
        raise ValueError("Límites de colección inválidos")
    opciones = {} if ollama_transport is None else {"transportar": ollama_transport}
    ollama = ClienteOllama(retencion_segundos=retencion_ollama_segundos, **opciones)
    root = temp_root if temp_root is not None else default_root()

    @asynccontextmanager
    async def lifespan(app):
        with (
            private_root(root),
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="cu04-settings") as settings_worker,
            ThreadPoolExecutor(max_workers=4, thread_name_prefix="cu04-redcap") as redcap_worker,
        ):
            app.state.settings_worker = settings_worker
            app.state.redcap_worker = redcap_worker
            fixtures = load_fixtures()
            configuration = (load_config(upload_lots, piloto=json.loads(fixtures[CONFIG]),
                                         asistida=ollama_asistida and perfil_asistido == "v2")
                             if upload_lots is not None else None)
            app.state.runs = LocalExecutions(root, clock, fixtures, ollama, limites_ollama, redcap_config,
                                              configuration, text_limit, ollama_asistida=ollama_asistida,
                                              perfil_asistido=perfil_asistido)
            sweeper = asyncio.create_task(app.state.runs.sweep())
            try:
                yield
            finally:
                try:
                    await app.state.runs.shutdown()
                finally:
                    sweeper.cancel()
                    with suppress(asyncio.CancelledError):
                        await sweeper

    app = FastAPI(
        title="CU-04 · Piloto local", version="1", lifespan=lifespan,
        openapi_url="/api/openapi.json", docs_url=None, redoc_url=None, redirect_slashes=False,
        responses={403: {"model": ErrorResponse}},
    )

    settings_path = settings_root if settings_root is not None else default_settings_root()
    if settings_path.resolve().is_relative_to(root.resolve()) or root.resolve().is_relative_to(settings_path.resolve()):
        raise ValueError("Las raíces de ajustes y ejecuciones deben ser independientes.")

    @app.middleware("http")
    async def protect(request: Request, call_next):
        hosts = request.headers.getlist("host")
        origins = request.headers.getlist("origin")
        expected = [f"http://{hosts[0]}"] if len(hosts) == 1 and hosts[0] in HOSTS else []
        local = request.client and request.client.host == "127.0.0.1" and expected
        mutating = request.method in {"POST", "PUT", "PATCH", "DELETE"}
        if not local or ((origins or mutating) and origins != expected):
            response = JSONResponse(
                {"detail": {"code": "forbidden_origin", "message": "El acceso requiere el origen local de la aplicación."}},
                status_code=403,
            )
        elif request.url.path.startswith("/api/settings/") and request.url.query:
            response = JSONResponse(
                {"detail": {"code": "invalid_input", "message": "Los ajustes no admiten parámetros de consulta."}},
                status_code=422,
            )
        elif ((request.method == "POST" and request.url.path == "/api/executions")
              or (request.method == "PUT" and request.url.path.startswith("/api/settings/"))):
            lengths = request.headers.getlist("content-length")
            sized = (len(lengths) == 1 and 1 <= len(lengths[0]) <= 4 and lengths[0].isascii()
                     and lengths[0].isdigit() and 1 <= int(lengths[0]) <= 4096)
            if not sized or "transfer-encoding" in request.headers:
                response = JSONResponse(
                    {"detail": {"code": "invalid_size", "message": "El JSON de entrada debe ocupar entre 1 y 4096 bytes."}},
                    status_code=413,
                )
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, error: RequestValidationError):
        if request.url.path.startswith("/api/settings/"):
            issue = (Issue(code="invalid_preferences",
                           message="Revisa el modelo local y usa https://redcap-pruebas.invalid/api/ o deja la URL vacía.")
                     if request.url.path.endswith("/preferences") else
                     Issue(code="invalid_credential", message="La operación o el formato de la credencial no es válido."))
            return JSONResponse(ErrorResponse(detail=issue).model_dump(), status_code=422)
        return JSONResponse(ErrorResponse(detail=selection_issue(error)).model_dump(), status_code=422)

    async def authorized(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    ) -> str:
        runs = request.app.state.runs
        runs.expire()
        if credentials is None or credentials.credentials not in runs.sessions:
            raise problem(401, "session_expired", "La sesión no está disponible o ha caducado.")
        return credentials.credentials

    def settings_error(status, code, message):
        async def handler(_request, _error):
            return JSONResponse(ErrorResponse(detail=Issue(code=code, message=message)).model_dump(), status_code=status)
        return handler

    app.add_exception_handler(PreferencesUnavailable, settings_error(
        503, "preferences_unavailable", "No se pudo acceder al archivo privado de preferencias.",
    ))
    app.add_exception_handler(CredentialStoreUnavailable, settings_error(
        503, "credential_store_unavailable", "El almacén seguro del sistema no está disponible o está bloqueado.",
    ))
    app.add_exception_handler(CredentialConflict, settings_error(
        409, "credential_conflict", "El estado de la credencial ha cambiado. Vuelve a abrir Ajustes.",
    ))
    vault = credential_store if credential_store is not None else NativeCredentialStore()
    preferences = PreferenceFile(settings_path)
    app.include_router(settings_routes(authorized, preferences, Credentials(vault), ollama))

    def motor_seleccionado():
        seleccion = preferences.load().inference
        if seleccion.mode == "rules":
            return None
        if seleccion.mode != "local" or seleccion.runtime != "ollama":
            raise ErrorOllama("ollama_unsupported")
        ollama.comprobar_modelo(seleccion.localModel)
        return seleccion.localModel

    Session = Annotated[str, Depends(authorized)]

    def owned(request: Request, token: str, run_id: str):
        execution = request.app.state.runs.current
        if not execution or execution.status.id != run_id or execution.owner != token:
            raise problem(404, "not_found", "El recurso solicitado no está disponible.")
        return execution

    @app.post("/api/session", status_code=201, responses={429: {"model": ErrorResponse}})
    async def new_session(request: Request, x_cu04_session: Annotated[str | None, Header()] = None) -> SessionInfo:
        if x_cu04_session != "new" or request.headers.getlist("x-cu04-session") != ["new"]:
            raise problem(403, "session_header_required", "Falta la cabecera de apertura de sesión.")
        session = request.app.state.runs.create_session()
        if session is None:
            raise problem(429, "session_limit", "Se ha alcanzado el límite de sesiones locales.")
        return session

    @app.delete("/api/session", status_code=204, responses={401: {"model": ErrorResponse}})
    async def close_session(request: Request, token: Session):
        request.app.state.runs.close_session(token)

    @app.get("/api/presentation", responses={401: {"model": ErrorResponse}})
    async def presentation(request: Request, response: Response, token: Session,
                           version: str | None = None) -> CollectionPresentation | TextPresentation | Presentation:
        runs = request.app.state.runs
        payload = Presentation(examples=list(EXAMPLES), fieldIds=runs.example_fields, uploadFieldIds=runs.upload_fields,
                               catalog=catalog_groups(runs.example_fields, runs.upload_fields, runs.upload_configuration))
        if version is None:
            return payload
        if version == "1.2":
            return CollectionPresentation(**payload.model_dump(), text=TextCapability(
                maxCodePoints=text_limit, inferenceMaxCodePoints=limites_ollama.max_caracteres_documento,
            ), collection=CollectionCapability(maxNotes=MAX_NOTES, maxNoteCodePoints=collection_note_limit,
                                               maxTotalCodePoints=collection_total_limit) if collection_enabled else None)
        if version == "1.1" and collection_enabled:
            response.headers["X-CU04-Presentation-Version"] = "1.2"
        if version != "1.1":
            raise problem(422, "presentation_version_unsupported", "La versión de presentación no está disponible.")
        return TextPresentation(**payload.model_dump(), text=TextCapability(
            maxCodePoints=text_limit, inferenceMaxCodePoints=limites_ollama.max_caracteres_documento,
        ))

    execution_responses = {
        **{code: {"model": ErrorResponse} for code in (401, 409, 413, 422, 503)},
        202: {"headers": {"Location": {"schema": {"type": "string"}, "description": "Ruta de consulta del estado"}}},
    }

    async def start_execution(request, response, token, selection, *, uploads=None, notas=()):
        runs = request.app.state.runs
        es_texto = isinstance(selection, TextSelection) or bool(notas)
        available = runs.upload_fields if es_texto or uploads is not None else runs.example_fields
        if not set(selection.fieldIds).issubset(available):
            raise problem(422, "invalid_fields", "Selecciona campos disponibles para esta entrada.")
        try:
            modelo = await asyncio.get_running_loop().run_in_executor(
                request.app.state.settings_worker, motor_seleccionado,
            )
            runs = request.app.state.runs
            runs.expire()
            if token not in runs.sessions:
                raise problem(401, "session_expired", "La sesión no está disponible o ha caducado.")
            if es_texto and modelo is None:
                raise problem(422, "local_model_required", "Selecciona un modelo Ollama local en Ajustes para usar texto propio.")
            if uploads is not None and modelo is None:
                raise problem(422, "local_model_required", "Selecciona un modelo Ollama local en Ajustes para cargar tus PDF.")
            status = runs.start(token, selection, modelo, uploads=uploads, notas=notas)
        except ErrorOllama as error:
            codigo = 422 if error.codigo in ("ollama_model_missing", "ollama_unsupported") else 503
            raise problem(codigo, error.codigo, str(error)) from None
        except OSError:
            raise problem(503, "temporary_storage", "El almacenamiento temporal no está disponible.") from None
        if status is None:
            raise problem(409, "execution_busy", "Ya hay una ejecución local activa o finalizando.")
        response.headers["Location"] = f"/api/executions/{status.id}"
        return status

    @app.post("/api/executions", status_code=202, responses=execution_responses)
    async def start(request: Request, response: Response, token: Session, selection: StartExecution) -> ExecutionStatus:
        return await start_execution(request, response, token, selection)

    @app.post("/api/executions/uploads", status_code=202, responses={
        **execution_responses, **{code: {"model": ErrorResponse} for code in (408, 415)},
    }, openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["selection", "files"], "properties": {
            "selection": {"type": "string", "description": "JSON con singlePatient y fieldIds"},
            "files": {"type": "array", "minItems": 1, "maxItems": MAX_FILES,
                      "items": {"type": "string", "format": "binary"}},
        },
    }}}}})
    async def upload(request: Request, response: Response, token: Session) -> ExecutionStatus:
        # Leer el cuerpo aquí asegura que Host, Origin y sesión ya fueron verificados.
        lengths = request.headers.getlist("content-length")
        if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
                or not 1 <= len(lengths[0]) <= 8 or not 1 <= int(lengths[0]) <= MAX_BODY_BYTES
                or "transfer-encoding" in request.headers):
            raise problem(413, "upload_size", "La carga debe incluir su tamaño y contener hasta 50 MiB de archivos.")
        types = request.headers.getlist("content-type")
        if len(types) != 1 or types[0].partition(";")[0].strip().lower() != "multipart/form-data":
            raise problem(415, "invalid_upload_format", "Envía la selección y los archivos como formulario multipart.")
        runs = request.app.state.runs
        if runs.uploading or runs.current or runs.job:
            raise problem(409, "execution_busy", "Ya hay una ejecución local activa o finalizando.")
        runs.uploading = True
        try:
            parser = MemoryMultipart(request.headers, bounded_body(request, int(lengths[0])),
                                     max_files=MAX_FILES, max_fields=1, max_part_size=4096)
            async with asyncio.timeout(UPLOAD_TIMEOUT):
                form = await parser.parse()
                try:
                    metadata = form.get("selection")
                    files = form.getlist("files")
                    if (not parser.finished or set(form) != {"selection", "files"} or not isinstance(metadata, str)
                            or not files or not all(isinstance(part, UploadFile) for part in files)):
                        raise problem(422, "invalid_input", "Indica la selección y adjunta uno o varios PDF.")
                    selection = Selection.model_validate_json(metadata)
                    documents = await validate_files(files)
                finally:
                    await form.close()
            return await start_execution(request, response, token, selection, uploads=documents)
        except ValidationError as error:
            issue = selection_issue(error)
            raise problem(422, issue.code, issue.message) from None
        except UploadSizeError:
            raise problem(413, "upload_size", "La carga no coincide con su tamaño declarado o supera 50 MiB.") from None
        except (MultiPartException, ClientDisconnect) as error:
            if isinstance(error, MultiPartException) and str(error).startswith("Too many files."):
                raise problem(413, "upload_count", f"Puedes cargar hasta {MAX_FILES} PDF por ejecución.") from None
            raise problem(422, "invalid_input", "La carga está incompleta o tiene un formato inválido.") from None
        except TimeoutError:
            raise problem(408, "upload_timeout", "La carga superó el tiempo máximo de 30 segundos.") from None
        finally:
            runs.uploading = False

    @app.post("/api/executions/text", status_code=202, responses={
        **execution_responses, **{code: {"model": ErrorResponse} for code in (408, 415)},
    }, openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": TextSelection.model_json_schema()},
    }}})
    async def start_text(request: Request, response: Response, token: Session) -> ExecutionStatus:
        runs = request.app.state.runs
        if runs.uploading or runs.current or runs.job:
            raise problem(409, "execution_busy", "Ya hay una ejecución local activa o finalizando.")
        runs.uploading = True
        try:
            async with asyncio.timeout(UPLOAD_TIMEOUT):
                body = await read_command_body(request, max_bytes=text_body_limit)
            try:
                selection = parse_json_model(body, _TEXT_SELECTION)
            except ValidationError as error:
                campos = {item["loc"][0] for item in error.errors(include_input=False) if item["loc"]}
                if "singlePatient" in campos:
                    raise problem(422, "single_patient_required", "Confirma que el texto corresponde a un único paciente.") from None
                if "fieldIds" in campos:
                    raise problem(422, "invalid_fields", "Selecciona al menos una variable habilitada, sin duplicados.") from None
                raise problem(422, "invalid_text", "La solicitud de texto no cumple el formato requerido.") from None
            except (ValueError, RecursionError):
                raise problem(422, "invalid_text", "La solicitud de texto no cumple el formato requerido.") from None
            if len(selection.text) > text_limit:
                raise problem(413, "text_too_long", f"El bloque admite hasta {text_limit} caracteres.")
            if not selection.text.strip():
                raise problem(422, "invalid_text", "Introduce un bloque de texto no vacío.")
            presupuesto = limites_ollama.max_caracteres_documento
            if len(selection.text) > presupuesto:
                raise problem(422, "text_exceeds_inference_budget",
                              f"El motor local admite hasta {presupuesto} caracteres en un bloque.")
            return await start_execution(request, response, token, selection)
        except UploadSizeError:
            raise problem(413, "text_body_too_large", "El cuerpo supera el límite HTTP o no coincide con su tamaño declarado.") from None
        except InvalidMediaType:
            raise problem(415, "invalid_text_media_type", "Envía el texto como application/json.") from None
        except TimeoutError:
            raise problem(408, "text_upload_timeout", "La recepción del texto superó el tiempo máximo.") from None
        finally:
            runs.uploading = False

    @app.post("/api/executions/sources", status_code=202, responses=execution_responses)
    async def start_collection(request: Request, response: Response, token: Session) -> ExecutionStatus:
        if not collection_enabled:
            raise problem(404, "collection_disabled", "La colección de fuentes no está habilitada.")
        maximum = MAX_BODY_BYTES + text_body_limit
        lengths = request.headers.getlist("content-length")
        if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
                or not 1 <= len(lengths[0]) <= 8 or not 1 <= int(lengths[0]) <= maximum
                or "transfer-encoding" in request.headers):
            raise problem(413, "upload_size", "El tamaño declarado no cumple el límite de recepción.")
        types = request.headers.getlist("content-type")
        if len(types) != 1 or types[0].partition(";")[0].strip().lower() != "multipart/form-data":
            raise problem(415, "invalid_upload_format", "Envía la colección como formulario multipart.")
        runs = request.app.state.runs
        if runs.uploading or runs.current or runs.job:
            raise problem(409, "execution_busy", "Ya hay una ejecución local activa o finalizando.")
        runs.uploading = True
        try:
            parser = CollectionMultipart(request.headers, bounded_body(request, int(lengths[0]), maximum),
                                         text_bytes=text_body_limit, maximum=maximum)
            async with asyncio.timeout(UPLOAD_TIMEOUT):
                form = await parser.parse()
                try:
                    if not parser.finished:
                        raise ValueError("Falta el cierre de la colección")
                    overhead = int(lengths[0]) - parser.files_size - parser.notes_size
                    if overhead > MAX_BODY_BYTES - MAX_TOTAL_BYTES:
                        raise UploadSizeError
                    selection = parse_json_model(form["selection"].encode("utf-8"), _COLLECTION_SELECTION)
                    files = []
                    notes = []
                    for order, (name, value) in enumerate(form.multi_items()[1:], 1):
                        if name == "files":
                            files.append(value)
                            continue
                        text = json.loads(value)
                        if not isinstance(text, str) or not text.strip():
                            raise ValueError("Nota inválida")
                        text.encode("utf-8")
                        if len(text) > collection_note_limit:
                            raise UploadSizeError
                        notes.append((order, text))
                    if not notes or len(notes) + len(files) < 2:
                        raise ValueError("Colección incompleta")
                    if sum(len(text) for _, text in notes) > collection_total_limit:
                        raise UploadSizeError
                    documents = await validate_files(files) if files else None
                finally:
                    await form.close()
            return await start_execution(request, response, token, selection, uploads=documents, notas=tuple(notes))
        except UploadSizeError:
            raise problem(413, "upload_size", "La colección supera un límite de tamaño o cantidad.") from None
        except (MultiPartException, ClientDisconnect, KeyError, ValueError, RecursionError):
            raise problem(422, "invalid_input", "La colección no cumple el contrato de entrada.") from None
        except TimeoutError:
            raise problem(408, "upload_timeout", "La recepción superó el tiempo máximo.") from None
        finally:
            runs.uploading = False

    protected = {code: {"model": ErrorResponse} for code in (401, 404)}

    @app.get("/api/executions/{run_id}", responses=protected)
    async def status(request: Request, token: Session, run_id: str) -> ExecutionStatus:
        return owned(request, token, run_id).status

    @app.get("/api/executions/{run_id}/result", responses={**protected, 409: {"model": ErrorResponse}})
    async def result(request: Request, token: Session, run_id: str) -> ExecutionResult | TextExecutionResult | CollectionResult:
        execution = owned(request, token, run_id)
        if execution.result is None:
            raise problem(409, "result_unavailable", "La ejecución no tiene un resultado disponible.")
        return execution.result

    def review_execution(request: Request, token: str, run_id: str):
        runs = request.app.state.runs
        runs.expire()
        session = runs.sessions.get(token)
        if session is None:
            raise problem(401, "session_expired", "La sesión no está disponible o ha caducado.")
        execution = owned(request, token, run_id)
        if request.scope["query_string"]:
            raise problem(422, "invalid_review_command", "La revisión no admite parámetros de consulta.")
        if execution.status.state not in COMPLETED or execution.review is None:
            raise problem(409, "review_unavailable", "La ejecución no tiene una revisión publicada.")
        return execution, session

    app.include_router(csv_routes(authorized, review_execution, problem, csv_format))
    app.include_router(redcap_routes(authorized, review_execution, problem, redcap_config))

    review_responses = {**protected, **{code: {"model": ErrorResponse} for code in (409, 422)}}

    @app.get("/api/executions/{run_id}/review", responses=review_responses)
    async def get_review(request: Request, token: Session, run_id: str):
        execution, _ = review_execution(request, token, run_id)
        return execution.automatic.snapshot_json(execution.review)

    @app.post("/api/executions/{run_id}/review/commands", responses={
        **review_responses, **{code: {"model": ErrorResponse} for code in (413, 415)},
        409: {"model": ReviewConflictResponse | ErrorResponse},
    })
    async def review_command(request: Request, token: Session, run_id: str):
        review_execution(request, token, run_id)
        try:
            body = await read_command_body(request)
        except UploadSizeError:
            raise problem(
                413, "invalid_size", "El cuerpo debe ocupar entre 1 y 65536 bytes y coincidir con su tamaño declarado.",
            ) from None
        except InvalidMediaType:
            raise problem(415, "unsupported_review_media_type", "Envía el comando como application/json.") from None
        # A partir de aquí no se cede el bucle: titularidad, versión y publicación son indivisibles.
        execution, session = review_execution(request, token, run_id)
        try:
            return execution.apply_review(parse_command(body), session)
        except VersionConflict as error:
            issue = ReviewConflictIssue(message="La revisión ha cambiado.", currentVersion=error.current_version)
            raise HTTPException(409, detail=issue.model_dump()) from None
        except InvalidCommand as error:
            raise problem(422, "invalid_review_command", str(error)) from None
        except InvalidValue as error:
            raise problem(422, "invalid_review_value", str(error)) from None

    @app.get("/api/executions/{run_id}/documents/{document_id}", response_class=Response, responses={
        **protected, 200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
    })
    async def document(request: Request, token: Session, run_id: str, document_id: str):
        execution = owned(request, token, run_id)
        path = execution.files.get(document_id)
        if execution.status.state in COMPLETED and path is not None:
            try:
                pdf = path.read_bytes()
            except OSError:
                raise problem(404, "not_found", "El documento no está disponible.") from None
            return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": "attachment"})
        raise problem(404, "not_found", "El documento no está disponible.")

    @app.get("/api/executions/{run_id}/text-blocks/{block_id}", responses=protected)
    async def original_text(request: Request, token: Session, run_id: str, block_id: str) -> OriginalText | OriginalCollectionText:
        execution = owned(request, token, run_id)
        if execution.contains_text and execution.status.state in COMPLETED and execution.automatic is not None:
            block = next((block for block in execution.automatic.documental.bloques if block.id == block_id), None)
            if block is not None:
                model = OriginalCollectionText if isinstance(execution.result, CollectionResult) else OriginalText
                return model(blockId=block.id, order=block.orden, text=block.contenido)
        raise problem(404, "not_found", "El recurso solicitado no está disponible.")

    @app.delete("/api/executions/{run_id}", status_code=204, responses=protected)
    async def delete(request: Request, token: Session, run_id: str):
        request.app.state.runs.delete(owned(request, token, run_id))

    if (dist / "index.html").is_file() and (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        async def frontend():
            return FileResponse(dist / "index.html", media_type="text/html")

    return app
