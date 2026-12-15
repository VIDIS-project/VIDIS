"""DOC-001: lectura local de PDF digitales y escaneados con procedencia."""

import os
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from uuid import uuid4
from typing import Sequence

import pymupdf

from src.ocr_benchmark import engines, paddle_adapter
from src.ocr_benchmark.config import FULL_PAGE, Settings
from src.ocr_benchmark.pdf import EngineError, Extraction, digital, image_regions

from .contracts import documental as contract
from .contracts.integridad_documental import EstadoEntrada, EstadoPagina


@dataclass(frozen=True)
class FuentePDF:
    nombre: str
    ruta: Path | None
    rechazo: str | None = None


@dataclass(frozen=True)
class LimitesLectura:
    paginas_por_pdf: int
    paginas_totales: int
    comprobar_vigencia: Callable[[], None]


@contextmanager
def _diagnosticos_privados():
    errores = pymupdf.TOOLS.mupdf_display_errors()
    avisos = pymupdf.TOOLS.mupdf_display_warnings()
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    try:
        yield
    finally:
        pymupdf.TOOLS.mupdf_warnings()
        pymupdf.TOOLS.mupdf_display_warnings(avisos)
        pymupdf.TOOLS.mupdf_display_errors(errores)


def _abrir_pdf(path: Path) -> pymupdf.Document:
    """Valida la admisión digital y comunica motivos seguros por archivo."""
    try:
        with path.open("rb") as archivo:
            cabecera = archivo.read(1024)
        if not cabecera:
            raise EngineError("PDF vacío")
        if b"%PDF-" not in cabecera:
            raise EngineError("Formato incompatible con PDF")
        pdf = pymupdf.open(path)
    except FileNotFoundError:
        raise EngineError("PDF ausente") from None
    except OSError:
        raise EngineError("PDF no accesible") from None
    except pymupdf.FileDataError:
        raise EngineError("PDF dañado o no abrible") from None

    if not pdf.is_pdf:
        motivo = "Formato incompatible con PDF"
    elif pdf.needs_pass:
        motivo = "PDF protegido con contraseña"
    elif not pdf.page_count:
        motivo = "PDF sin páginas"
    else:
        return pdf
    pdf.close()
    raise EngineError(motivo)


ROOT = Path(__file__).resolve().parents[2]
OCR_DATA = ROOT / "data" / "ocr_benchmark"
OCR_TIMEOUT = 180


def _ajustes_ocr() -> Settings:
    return Settings("cu04", 300, "spa+glg+fra+eng", 3, 6, 4, (),
                    paddle_mkldnn=False, paddle_det_unclip_ratio=1.8,
                    paddle_det_limit_side_len=960)


def _bloques_ocr(extraido: Extraction) -> list[dict]:
    # Tesseract entrega palabras y una clave de línea; Paddle entrega líneas.
    if extraido.blocks and extraido.blocks[0].source == "tesseract":
        grupos = (list(palabras) for _, palabras in groupby(
            extraido.blocks, key=lambda bloque: bloque.line))
    else:
        grupos = ([bloque] for bloque in extraido.blocks)
    elementos = []
    for orden, palabras in enumerate(grupos, start=1):
        caja = (min(p.bbox[0] for p in palabras), min(p.bbox[1] for p in palabras),
                max(p.bbox[2] for p in palabras), max(p.bbox[3] for p in palabras))
        elementos.append({"id": f"B{orden}", "clase": "texto",
                          "contenido": " ".join(p.text for p in palabras), "orden": orden,
                          "localizador": (",".join(f"{coordinate:.6f}" for coordinate in caja)
                                          if all(p.localized for p in palabras) else None)})
    return elementos


class _OCRLocal:
    """Inicializa los motores solo para páginas escaneadas y cierra sus procesos."""

    def __init__(self, limites: LimitesLectura | None):
        self.comprobar_vigencia = limites.comprobar_vigencia if limites is not None else None
        # Ollama puede conservar un modelo cargado entre ejecuciones. La web reserva la GPU para él.
        self.device = os.environ.get("CU04_OCR_DEVICE", "cpu" if limites is not None else "auto")
        self.settings = _ajustes_ocr()
        self.principal = None
        self.contingencia = None
        self.error_inicial = None

    def close(self):
        for motor in (self.principal, self.contingencia):
            if motor is not None:
                motor.close()

    def _paddle(self):
        if self.error_inicial is not None:
            raise EngineError(self.error_inicial)
        if self.principal is None:
            python = Path(os.environ.get("CU04_OCR_PADDLE_PYTHON", OCR_DATA / "paddle/bin/python"))
            modelos = Path(os.environ.get("CU04_OCR_MODELS", OCR_DATA / "modelos"))
            if not python.is_file() or not all(
                (modelos / "official_models" / nombre).is_dir()
                for nombre in ("PP-OCRv6_small_det", "PP-OCRv6_small_rec")
            ):
                self.error_inicial = "Entorno o pesos locales de Paddle no configurados"
                raise EngineError(self.error_inicial)
            if self.device not in ("cpu", "gpu", "auto"):
                self.error_inicial = "Dispositivo Paddle inválido; debe ser cpu, gpu o auto"
                raise EngineError(self.error_inicial)
            try:
                self.principal = paddle_adapter.paddle_engine(
                    "pp-ocrv6", self.settings, self.device, python, modelos,
                    OCR_TIMEOUT, OCR_TIMEOUT, check_active=self.comprobar_vigencia)
            except EngineError as error:
                self.error_inicial = str(error)
                raise
        return self.principal

    def _tesseract(self):
        if self.contingencia is None:
            binario = Path(os.environ.get("CU04_OCR_TESSERACT_BIN", OCR_DATA / "tesseract/root/usr/bin/tesseract"))
            datos = Path(os.environ.get("CU04_OCR_TESSDATA_PREFIX", OCR_DATA / "tesseract/root/usr/share/tesseract-ocr/5/tessdata"))
            bibliotecas = OCR_DATA / "tesseract/root/usr/lib/x86_64-linux-gnu"
            self.contingencia = engines.tesseract(
                self.settings, OCR_TIMEOUT,
                executable=binario if binario.is_file() else None,
                tessdata_prefix=datos if datos.is_dir() else None,
                library_path=bibliotecas if binario.is_file() and bibliotecas.is_dir() else None,
                check_active=self.comprobar_vigencia)
        return self.contingencia

    def leer(self, pagina, referencia: dict, caja=FULL_PAGE) -> tuple[Extraction, list[dict], bool]:
        try:
            extraido = self._paddle().extract(pagina, caja, (), "pagina")
        except EngineError as error:
            # El motivo lo emite el adaptador local y no incluye texto del PDF.
            if self.comprobar_vigencia is not None:
                self.comprobar_vigencia()
            motivo = str(error)
            if error.fatal and self.principal is not None:
                self.principal.close()
                self.principal = None
            incidencia = {"motivo": motivo,
                          "efecto": "Lectura con contingencia OCR Tesseract; revisar posibles degradaciones en tablas, formularios o manuscritos",
                          "referencia": referencia}
            try:
                extraido = self._tesseract().extract(pagina, caja, (), "pagina")
            except EngineError as secundario:
                incidencia["efecto"] = "Sin texto recuperado: falló también la contingencia OCR Tesseract"
                return Extraction(), [incidencia, {
                    "motivo": str(secundario), "efecto": "Lectura OCR no disponible",
                    "referencia": referencia}], True
            if not extraido.blocks:
                incidencia["efecto"] = "Sin texto recuperado con la contingencia OCR Tesseract"
            return extraido, [incidencia], True
        if not extraido.blocks:
            imagen = caja != FULL_PAGE
            return extraido, [{"motivo": ("OCR principal no recuperó texto en región de imagen"
                                         if imagen else "OCR principal no recuperó texto en página con contenido visual"),
                               "efecto": ("Región sin texto OCR recuperado" if imagen
                                          else "Página sin texto recuperado"),
                               "referencia": referencia}], False
        return extraido, [], False


def _tiene_contenido_visual(pagina: pymupdf.Page) -> bool:
    if not any(tipo != "ignore-text" for tipo, _ in pagina.get_bboxlog()):
        return False
    rect = pagina.rect
    if rect.is_empty:
        return False
    escala = min(1.0, 1000 / max(rect.width, rect.height))
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala), colorspace=pymupdf.csGRAY,
                            alpha=False, annots=False)
    return any(value < 245 for value in pix.samples)


def _caja_elemento(elemento: dict) -> pymupdf.Rect:
    return pymupdf.Rect(tuple(float(v) for v in elemento["localizador"].split(",")))


def _fusionar_elementos(digitales: list[dict], ocr: list[dict]) -> list[dict]:
    """Suprime texto coincidente y solapado, conservando el bloque digital."""
    unidos = list(digitales)
    for candidato in ocr:
        caja = _caja_elemento(candidato)
        if any(candidato["contenido"].strip().casefold() == previo["contenido"].strip().casefold()
               and (caja & _caja_elemento(previo)).get_area() / max(caja.get_area(), 1e-9) > .5
               for previo in unidos):
            continue
        unidos.append(candidato)
    unidos.sort(key=lambda e: (round((_caja_elemento(e).y0 + _caja_elemento(e).y1) / 2, 3),
                               _caja_elemento(e).x0))
    for orden, elemento in enumerate(unidos, start=1):
        elemento["id"] = f"B{orden}"
        elemento["orden"] = orden
    return unidos


def _leer_pagina(pdf: pymupdf.Document, numero: int, doc_id: str,
                ocr: _OCRLocal) -> tuple[dict, list[dict]]:
    referencia = {"documento_id": doc_id, "pagina": numero}
    elementos = []
    try:
        pagina = pdf[numero - 1]
        extraido = digital(pagina, FULL_PAGE, ())
        visual_sin_texto = not extraido.blocks and _tiene_contenido_visual(pagina)
    except (RuntimeError, EngineError):
        estado: EstadoPagina = "error_de_procesamiento"
        incidencias = [{
            "motivo": "No se pudo leer la página", "efecto": "Lectura digital incompleta",
            "referencia": referencia,
        }]
    else:
        for orden, (_, palabras) in enumerate(groupby(extraido.blocks, key=lambda bloque: bloque.line), start=1):
            palabras = list(palabras)
            caja = (
                min(p.bbox[0] for p in palabras), min(p.bbox[1] for p in palabras),
                max(p.bbox[2] for p in palabras), max(p.bbox[3] for p in palabras),
            )
            elementos.append({
                "id": f"B{orden}", "clase": "texto",
                "contenido": " ".join(p.text for p in palabras), "orden": orden,
                "localizador": ",".join(f"{coordinate:.4f}" for coordinate in caja),
            })
        estado = (
            "recuperacion_limitada" if extraido.warnings and elementos else
            "contenido_disponible" if elementos else "sin_texto_recuperado"
        )
        incidencias = [
            {"motivo": aviso, "efecto": "Lectura digital limitada", "referencia": referencia}
            for aviso in extraido.warnings
        ]
        if elementos and ocr is not None:
            regiones = image_regions(pagina, FULL_PAGE)
            recuperados = []
            lectura_mixta_limitada = False
            for indice, caja in enumerate(regiones, start=1):
                extra_ocr, avisos, contingencia = ocr.leer(
                    pagina, {**referencia, "region": f"imagen_{indice}"}, caja)
                recuperados.extend(_bloques_ocr(extra_ocr))
                incidencias.extend(avisos)
                lectura_mixta_limitada |= bool(avisos) or contingencia
            if regiones:
                elementos = _fusionar_elementos(elementos, recuperados)
                estado = ("recuperacion_limitada" if lectura_mixta_limitada or extraido.warnings else
                          "contenido_disponible")
                return {"numero": numero, "naturaleza": "mixto", "estado": estado,
                        "elementos": elementos}, incidencias
        if visual_sin_texto:
            recuperado, avisos, contingencia = ocr.leer(pagina, {**referencia, "region": "pagina_completa"})
            elementos = _bloques_ocr(recuperado)
            if pdf.is_repaired:
                for elemento in elementos:
                    elemento["localizador"] = None
            incidencias.extend(avisos)
            estado = ("recuperacion_limitada" if elementos and contingencia else
                      "contenido_disponible" if elementos else "sin_texto_recuperado")
            return {"numero": numero, "naturaleza": "escaneado", "estado": estado,
                    "elementos": elementos}, incidencias
    return {"numero": numero, "naturaleza": "digital", "estado": estado, "elementos": elementos}, incidencias


def _procesar_pdf(fuente: FuentePDF, doc_id: str, limites: LimitesLectura | None,
                  paginas_restantes: int, ocr: _OCRLocal) -> tuple[dict, list[dict]]:
    documento = {"id": doc_id, "nombre_archivo": fuente.nombre, "paginas": []}
    try:
        if fuente.ruta is None:
            raise EngineError(fuente.rechazo or "PDF no disponible")
        pdf = _abrir_pdf(fuente.ruta)
        if limites is not None and (len(pdf) > limites.paginas_por_pdf or len(pdf) > paginas_restantes):
            pdf.close()
            raise EngineError("El PDF supera el límite de páginas por archivo o por carga")
    except EngineError as error:
        return {**documento, "estado_validacion": "rechazado", "numero_paginas": 0}, [{
            "motivo": str(error), "efecto": "Archivo no procesable",
            "referencia": {"documento_id": doc_id},
        }]

    incidencias = []
    with pdf:
        numero_paginas = len(pdf)
        for numero in range(1, numero_paginas + 1):
            if limites is not None:
                limites.comprobar_vigencia()
            pagina, avisos = _leer_pagina(pdf, numero, doc_id, ocr)
            documento["paginas"].append(pagina)
            incidencias.extend(avisos)
    return {**documento, "estado_validacion": "admitido", "numero_paginas": numero_paginas}, incidencias


def leer_pdf_digital(paths: Sequence[Path | FuentePDF] | Path,
                     single_patient: bool | None = None, *,
                     limites: LimitesLectura | None = None) -> contract.EntradaDocumental:
    """Procesa uno o varios PDF de un mismo paciente declarado."""
    if isinstance(paths, Path):
        paths = [paths]

    if not paths or single_patient is not True:
        if not paths:
            motivo = "No se proporcionaron archivos PDF"
        elif single_patient is False:
            motivo = "La entrada declara varios pacientes"
        else:
            motivo = "Falta declaración de paciente único"
        return contract.desde_datos({
            "id": "E1",
            "estado_global": "entrada_no_admitida",
            "documentos": [],
            "incidencias": [{"motivo": motivo, "efecto": "Entrada no admitida"}],
        })

    documentos = []
    incidencias = []
    restantes = limites.paginas_totales if limites is not None else 0
    ocr = _OCRLocal(limites)
    try:
        with _diagnosticos_privados() if limites is not None else nullcontext():
            for indice, path in enumerate(paths, start=1):
                if limites is not None:
                    limites.comprobar_vigencia()
                fuente = FuentePDF(path.name, path) if isinstance(path, Path) else path
                documento, avisos = _procesar_pdf(fuente, f"D{indice}", limites, restantes, ocr)
                restantes -= documento["numero_paginas"]
                documentos.append(documento)
                incidencias.extend(avisos)
    finally:
        ocr.close()

    if not any(pagina["elementos"] for documento in documentos for pagina in documento["paginas"]):
        estado_global: EstadoEntrada = "sin_contenido_utilizable"
    elif incidencias:
        estado_global = "procesado_con_incidencias"
    else:
        estado_global = "procesado_sin_incidencias_detectadas"

    return contract.desde_datos({
        "id": "E1",
        "estado_global": estado_global,
        "documentos": documentos,
        "incidencias": incidencias,
    })


def leer_texto_pegado(texto: str, single_patient: bool | None, *, max_caracteres: int = 8000):
    """Admite el bloque original con una política documental independiente del motor."""
    from .contracts.documental import BloqueTexto, EntradaTexto, IncidenciaTexto

    motivo = None
    if single_patient is not True:
        motivo = "Se requiere declarar un único paciente."
    elif len(texto) > max_caracteres:
        motivo = "El bloque supera el límite documental."
    elif not texto.strip():
        motivo = "El bloque de texto está vacío."
    return EntradaTexto(
        esquema="DOC-001", version_esquema="1.1", modalidad="texto_pegado", id=uuid4().hex,
        estado_global="entrada_no_admitida" if motivo else "procesado_sin_incidencias_detectadas",
        bloques=[] if motivo else [BloqueTexto(id="T1", orden=1, contenido=texto)],
        incidencias=[IncidenciaTexto(motivo=motivo, efecto="La entrada no se procesa.")] if motivo else [],
    )
