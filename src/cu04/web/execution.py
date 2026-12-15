"""Sesiones en memoria y ciclo de vida de una ejecución local."""

import asyncio
import hashlib
import json
import secrets
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

from .presentation import (
    CollectionResult, Example, ExecutionResult, ExecutionStatus, Issue, Selection, SessionInfo, StartExecution, TextExecutionResult, TextSelection, present_result,
)
from .temporaries import create_run_directory, write_private_file
from .uploads import PAGES_PER_FILE, PAGES_TOTAL, RUN_TIMEOUT, UploadedPDF
from ..definiciones_asistidas import PerfilAsistido
from ..adaptador_llm import AdaptadorLLM, ConfiguracionLLM, LimitesLLM
from ..doc import FuentePDF, LimitesLectura
from ..ollama import ClienteOllama
from ..diagnosticos import MENSAJES
from ..orquestacion import ejecutar
from ..procedencia_llm import FixtureLocal
from ..incorporacion import UpdateSession, UpdateSource
from ..redcap import SyntheticRedcapAdapter
from .redcap_config import SyntheticRedcapConfig
from ..revision import AutomaticBase, Command, ReviewSnapshot

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
EXAMPLES = (
    Example(id="seguimiento", title="Seguimiento explícito", filename="onco_digital_seguimiento.pdf"),
    Example(id="consulta", title="Consulta genérica", filename="onco_digital_consulta.pdf"),
)
# La lista permite únicamente los bytes sintéticos versionados, incluso si se sustituye un archivo local.
HASHES = {
    "onco_digital_seguimiento.pdf": "b62bb9942f7f3cde080435efc3bd8f5fdb8883fbdcaab24b612b2015cc87da06",
    "onco_digital_consulta.pdf": "70bacf5eb91c95e945019349d2041ac5e234b97f1c1269b215ef50353bbb250e",
    "onco_309_342_367.json": "6c2dcdbeca0c08f5b23d0e2e371e625e05b9a68947a9de20ab94fc3d97a8877e",
}
CONFIG = "onco_309_342_367.json"
SESSION_TTL = 30 * 60
SESSION_LIMIT = 16


def load_fixtures() -> dict[str, bytes]:
    fixtures = {}
    for filename, digest in HASHES.items():
        try:
            with (FIXTURES / filename).open("rb") as source:
                data = source.read(1024 * 1024 + 1)
        except OSError:
            raise RuntimeError("No se pudieron leer las fixtures sintéticas del piloto.") from None
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("Una fixture del piloto no coincide con la versión sintética autorizada.")
        fixtures[filename] = data
    return fixtures


@dataclass(frozen=True)
class LocalSession:
    deadline: float
    actor: str
    redcap: UpdateSession | None = None


@dataclass(frozen=True)
class CsvPreviewRef:
    id: str
    version: int


@dataclass(frozen=True)
class CsvPreview(CsvPreviewRef):
    operation: str
    content: bytes


@dataclass
class Execution:
    owner: str
    directory: Path | None
    status: ExecutionStatus
    modelo: str | None = None
    result: ExecutionResult | TextExecutionResult | CollectionResult | None = None
    automatic: AutomaticBase | None = None
    review: ReviewSnapshot | None = None
    csv_preview: CsvPreview | None = None
    research_csv_preview: CsvPreviewRef | None = None
    synthetic_example: bool = False
    contains_text: bool = False
    redcap_source: UpdateSource | None = field(default=None, repr=False)
    files: dict[str, Path] = field(default_factory=dict)
    stopped: Event = field(default_factory=Event)

    def apply_review(self, command: Command, session: LocalSession) -> dict:
        operation = self.automatic.apply(self.review, command, actor=session.actor, now=datetime.now(timezone.utc))
        snapshot = self.automatic.snapshot_json(operation.review)
        if operation.changed:
            self.csv_preview = None
            self.research_csv_preview = None
            if session.redcap is not None and self.redcap_source is not None:
                self.redcap_source = replace(self.redcap_source, snapshot=snapshot)
                session.redcap.publish(self.redcap_source)
        self.review = operation.review
        return {"changed": operation.changed, "invalidatedFieldIds": list(operation.invalidated_field_ids),
                "review": snapshot}

    def check_active(self):
        if self.stopped.is_set():
            raise TimeoutError("Ejecución finalizada")


class LocalExecutions:
    """La gestión de sesiones y estados ocurre en el bucle principal."""

    def __init__(self, root, clock, fixtures, ollama: ClienteOllama, limites_ollama: LimitesLLM,
                 redcap: SyntheticRedcapConfig | None = None, upload_configuration: dict | None = None,
                 text_limit: int = 8000, *, ollama_asistida: bool = True,
                 perfil_asistido: PerfilAsistido = "v2"):
        self.root = root
        self.text_limit = text_limit
        self.clock = clock
        self.fixtures = fixtures
        self.example_fields = [field["id"] for field in json.loads(fixtures[CONFIG])["fields"]]
        self.upload_configuration = upload_configuration
        self.upload_fields = (self.example_fields if upload_configuration is None
                              else [field["id"] for field in upload_configuration["fields"]])
        self.ollama = ollama
        self.limites_ollama = limites_ollama
        self.ollama_asistida = ollama_asistida
        self.perfil_asistido = perfil_asistido
        self.redcap = redcap
        self.sessions: dict[str, LocalSession] = {}
        self.current: Execution | None = None
        self.pending_cleanup: set[Path] = set()
        self.job: asyncio.Task | None = None
        self.uploading = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cu04-local")

    def create_session(self) -> SessionInfo | None:
        self.expire()
        if len(self.sessions) >= SESSION_LIMIT:
            return None
        token = secrets.token_urlsafe(32)
        deadline = self.clock() + SESSION_TTL
        update = None
        if self.redcap is not None:
            update = UpdateSession(SyntheticRedcapAdapter(self.redcap.transport),
                                   live=lambda: self.clock() < deadline, permits=self.redcap.permits)
        self.sessions[token] = LocalSession(deadline, secrets.token_urlsafe(24), update)
        return SessionInfo(token=token, expiresIn=SESSION_TTL)

    def expire(self):
        now = self.clock()
        for token, session in list(self.sessions.items()):
            if session.deadline <= now:
                self.close_session(token)

    async def sweep(self):
        while True:
            await asyncio.sleep(0.5)
            self.expire()
            for directory in list(self.pending_cleanup):
                self._remove_files(directory)

    def close_session(self, token: str):
        session = self.sessions.get(token)
        if session is not None and session.redcap is not None:
            session.redcap.close()
        self.sessions.pop(token, None)
        if self.current and self.current.owner == token:
            self.delete(self.current)

    def start(self, owner: str, request: Selection, modelo: str | None = None, *,
              uploads: list[UploadedPDF] | None = None, notas: tuple[tuple[int, str], ...] = ()) -> ExecutionStatus | None:
        if self.current or self.job or (self.uploading and isinstance(request, StartExecution)):
            return None
        if self.pending_cleanup:
            raise OSError("Limpieza temporal pendiente")
        run_id = secrets.token_urlsafe(24)
        text = request.text if isinstance(request, TextSelection) else None
        directory = None if uploads is None and (text is not None or notas) else self.root / f"run-{run_id}"
        if directory is not None:
            create_run_directory(directory)
        example = None
        if isinstance(request, StartExecution):
            example = next(item.filename for item in EXAMPLES if item.id == request.exampleId)
        received = ExecutionStatus(id=run_id, state="recibida")
        execution = Execution(owner, directory, received.model_copy(), modelo, synthetic_example=example is not None,
                              contains_text=text is not None or bool(notas))
        self.current = execution
        self.job = asyncio.create_task(self._run(execution, frozenset(request.fieldIds), example, uploads, text, notas))
        return received

    def _process(self, execution: Execution, selected: frozenset[str], example: str | None,
                 uploads: list[UploadedPDF] | None, text: str | None, notas: tuple[tuple[int, str], ...], report):
        opciones = {}
        archivos = {}
        own_source = text is not None or uploads is not None or bool(notas)
        if notas:
            opciones["notas"] = notas
        if text is not None or notas and uploads is None:
            fuentes = []
            if text is not None:
                opciones.update(texto=text, limite_texto=self.text_limit)
        elif uploads is None:
            ruta = execution.directory / example
            write_private_file(ruta, self.fixtures[example])
            fuentes = [ruta]
            archivos["D1"] = ruta
        else:
            fuentes = []
            for index, upload in enumerate(uploads, 1):
                execution.check_active()
                ruta = None
                if upload.data is not None:
                    doc_id = f"D{index}"
                    ruta = execution.directory / f"{doc_id}.pdf"
                    write_private_file(ruta, upload.data)
                    archivos[doc_id] = ruta
                fuentes.append(FuentePDF(upload.filename, ruta, upload.rejection))
            uploads.clear()
            opciones["limites_lectura"] = LimitesLectura(PAGES_PER_FILE, PAGES_TOTAL, execution.check_active)
        if execution.modelo is not None:
            def transport(path, payload, timeout):
                execution.check_active()
                return self.ollama.transportar(path, payload, timeout)

            fixture = FixtureLocal(example, self.fixtures[example]) if not own_source else None
            modo = "documentos_locales" if own_source else "local"
            retencion = self.ollama.retencion_segundos if fixture is not None else 0
            cliente = replace(self.ollama, transportar=transport, retencion_segundos=retencion)
            opciones["motor"] = AdaptadorLLM(
                ConfiguracionLLM(execution.modelo, modo=modo, **asdict(self.limites_ollama)),
                cliente, fixture, asistida=self.ollama_asistida, perfil_asistido=self.perfil_asistido,
            )
        config = self.upload_configuration if own_source else None
        if config is None and (text is not None or notas):
            config = json.loads(self.fixtures[CONFIG])
        if config is None:
            config = execution.directory / CONFIG
            write_private_file(config, self.fixtures[CONFIG])
        package = ejecutar(fuentes, config, True, report, field_ids=selected, **opciones)
        impediment = package.primer_impedimento()
        if impediment:
            etapa, outcome = impediment
            diagnostico = next((d for d in package.diagnosticos if d.ordinal is None), None)
            issue = Issue(
                code=outcome.codigo, message=MENSAJES[diagnostico.codigo] if diagnostico else outcome.motivo,
                stage=etapa, diagnosticId=package.diagnostico_id if diagnostico else None,
                diagnosticCode=diagnostico.codigo if diagnostico else None,
            )
            return outcome.estado, issue, None, {}, None
        automatic = AutomaticBase(
            package.documental, package.clinica, package.preparacion, package.configuracion_completa, package.campos,
        )
        result = present_result(execution.status.id, package, uploaded=uploads is not None,
                                presupuesto_coleccion=self.limites_ollama.max_caracteres_documento)
        admitted = ({source.id for source in result.sources if source.kind == "pdf" and source.url}
                    if isinstance(result, CollectionResult)
                    else set() if text is not None else {doc.id for doc in result.documents})
        for doc_id, ruta in archivos.items():
            if doc_id not in admitted:
                ruta.unlink()
        has_issues = result.issues or any(
            field["estado_clinico"] != "respaldado" or field["estado_preparacion"] != "validado"
            for field in package.campos
        )
        state = "completada_con_incidencias" if has_issues else "completada"
        files = {doc_id: archivos[doc_id] for doc_id in admitted if doc_id in archivos}
        return state, None, result, files, automatic

    async def _run(self, execution: Execution, selected: frozenset[str], example: str | None,
                   uploads: list[UploadedPDF] | None, text: str | None, notas: tuple[tuple[int, str], ...]):
        loop = asyncio.get_running_loop()
        execution.status.state = "en_curso"

        def report(stage):
            execution.check_active()
            loop.call_soon_threadsafe(setattr, execution.status, "stage", stage)

        try:
            work = loop.run_in_executor(self.executor, self._process, execution, selected, example, uploads, text, notas, report)
            is_own_source = uploads is not None or text is not None or bool(notas)
            text = None
            notas = ()
            if is_own_source:
                done, _ = await asyncio.wait({work}, timeout=RUN_TIMEOUT)
                if not done:
                    execution.stopped.set()
                    execution.status.state = "fallida"
                    execution.status.issue = Issue(code="execution_timeout", message="La extracción superó el tiempo máximo.")
                    await asyncio.gather(asyncio.shield(work), return_exceptions=True)
                    return
            state, issue, result, files, automatic = await asyncio.shield(work)
            self.expire()
            if self.current is not execution or execution.stopped.is_set():
                return
            execution.automatic = automatic
            execution.review = automatic.initial(execution.status.id) if automatic is not None else None
            execution.status.state = state
            execution.status.issue = issue
            execution.result = result
            execution.files = files
        except asyncio.CancelledError:
            execution.stopped.set()
            await asyncio.gather(work, return_exceptions=True)
            raise
        except Exception:
            self.expire()
            if self.current is execution and not execution.stopped.is_set():
                execution.status.state = "fallida"
                execution.status.issue = Issue(code="pipeline_failed", message="No se pudo completar el recorrido documental y clínico.")
        finally:
            self.job = None
            if execution.directory is not None and (self.current is not execution or execution.result is None):
                self._remove_files(execution.directory)

    def delete(self, execution: Execution):
        session = self.sessions.get(execution.owner)
        if session is not None and session.redcap is not None:
            session.redcap.publish(None)
        execution.redcap_source = None
        execution.stopped.set()
        execution.result = None
        execution.automatic = None
        execution.review = None
        execution.csv_preview = None
        execution.research_csv_preview = None
        execution.files.clear()
        self.current = None
        if self.job is None and execution.directory is not None:
            self._remove_files(execution.directory)

    def _remove_files(self, directory: Path):
        try:
            shutil.rmtree(directory)
        except FileNotFoundError:
            pass
        except OSError:
            self.pending_cleanup.add(directory)
            return
        self.pending_cleanup.discard(directory)

    async def shutdown(self):
        for token in list(self.sessions):
            self.close_session(token)
        if self.job:
            await self.job
        self.executor.shutdown()
