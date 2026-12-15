"""Configuración pública y anotaciones locales en coordenadas relativas."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
WORK = DATA / "ocr_benchmark"
BBox = tuple[float, float, float, float]
FULL_PAGE: BBox = (0, 0, 1, 1)
KINDS = {"digital", "impreso", "formulario", "manuscrito", "tabla", "mixto"}
ROI_KINDS = KINDS | {"texto", "casilla"}
EXCLUSION_REASONS = {"ilegible", "tapada", "ambigua", "no_transcrita", "grafico"}
REVIEW_STATUS = "ilegible_revisar"
TESSERACT_MODES = {3, 4, 6, 7, 8, 11, 12, 13}
EDITORIAL = re.compile(
    r"\[(?:[^\[\]]*(?:ILEGIBLE|NO LEGIBLE|NO SE LEE|DUDOS|MARCA (?:MANUAL|AMBIGUA)"
    r"|GR[ÁA]FIC|TAPAD|OCULT|AMBIGU|NO TRANSCRIT)[^\[\]]*|\s*(?:\?+|…|\.{3})\s*)\]",
    re.IGNORECASE,
)


class ConfigError(ValueError):
    """Mensaje validado que puede mostrarse sin exponer material de entrada."""


def local_path(path: Path, base: Path = DATA) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(base.resolve()):
        raise ConfigError("La ruta debe quedar dentro del directorio local indicado.")
    return resolved


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise ConfigError("No se pudo leer el archivo JSON esperado.") from None


def bounds(values) -> BBox:
    if (
        not isinstance(values, list)
        or len(values) != 4
        or any(type(value) not in {int, float} for value in values)
    ):
        raise ConfigError("Cada rectángulo requiere cuatro coordenadas numéricas.")
    x0, y0, x1, y1 = values
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ConfigError("Las coordenadas deben estar ordenadas y comprendidas entre 0 y 1.")
    return x0, y0, x1, y1


def overlaps(a: BBox, b: BBox) -> bool:
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


@dataclass(frozen=True)
class Document:
    key: str
    label: str
    path: Path
    kind: str
    pages: tuple[int, ...]
    case: str | None = None


@dataclass(frozen=True)
class Cell:
    row: int
    column: int
    bbox: BBox
    text: str


@dataclass(frozen=True)
class Region:
    document: str
    page: int
    key: str
    label: str
    kind: str
    bbox: BBox
    status: str = "pendiente"
    reason: str | None = None
    text: str | None = None
    checkbox: str | None = None
    cells: tuple[Cell, ...] = ()


@dataclass(frozen=True)
class Settings:
    dataset: str
    dpi: int
    tesseract_languages: str
    tesseract_page_psm: int
    tesseract_region_psm: int
    cpu_threads: int
    documents: tuple[Document, ...]
    paddle_mkldnn: bool = False
    paddle_det_unclip_ratio: float = 1.5
    paddle_det_limit_side_len: int | None = None


def validate_dpi(dpi) -> int:
    if type(dpi) is not int or not 72 <= dpi <= 600:
        raise ConfigError("La resolución debe estar entre 72 y 600 DPI.")
    return dpi


def validate_psm(mode) -> int:
    if type(mode) is not int or mode not in TESSERACT_MODES:
        raise ConfigError("Modo de segmentación de Tesseract no soportado.")
    return mode


def validate_paddle_options(mkldnn=False, unclip_ratio=1.5, limit_side_len=None):
    if type(mkldnn) is not bool:
        raise ConfigError("La opción mkldnn de Paddle debe ser booleana.")
    if type(unclip_ratio) not in {int, float} or not 0.5 <= float(unclip_ratio) <= 5.0:
        raise ConfigError("det_unclip_ratio debe estar entre 0.5 y 5.0.")
    if limit_side_len is not None and (type(limit_side_len) is not int or not 320 <= limit_side_len <= 8192):
        raise ConfigError("det_limit_side_len debe ser un entero entre 320 y 8192.")
    return mkldnn, float(unclip_ratio), limit_side_len


def positive_int(value) -> bool:
    return type(value) is int and value > 0


def valid_key(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,60}", value) is not None


def load_config(path: Path, inputs: Path) -> Settings:
    data = read_json(path)
    try:
        if data["version"] != 1 or data["dataset"] not in {"clinico", "sintetico"}:
            raise ConfigError("Versión o conjunto de datos desconocido.")
        dpi = validate_dpi(data["dpi"])
        tess = data["tesseract"]
        if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", tess["languages"]):
            raise ConfigError("Los idiomas de Tesseract deben estar separados por +.")
        for mode in (tess["page_psm"], tess["region_psm"]):
            validate_psm(mode)
        paddle_cfg = data.get("paddle", {})
        if not isinstance(paddle_cfg, dict) or set(paddle_cfg) - {"mkldnn", "det_unclip_ratio", "det_limit_side_len"}:
            raise ConfigError("La sección paddle contiene opciones desconocidas.")
        mkldnn, unclip_ratio, limit_side_len = validate_paddle_options(
            paddle_cfg.get("mkldnn", False),
            paddle_cfg.get("det_unclip_ratio", 1.5),
            paddle_cfg.get("det_limit_side_len"),
        )
        threads = data["cpu_threads"]
        if not positive_int(threads):
            raise ConfigError("El número de hilos debe ser un entero positivo.")
        docs = []
        for i, entry in enumerate(data["documents"], 1):
            key, kind, pages = entry["id"], entry["kind"], entry["pages"]
            case = entry.get("case")
            if case is not None and not valid_key(case):
                raise ConfigError("La clave de muestra clínica (case) es inválida.")
            if not valid_key(key) or kind not in KINDS or not pages or not all(map(positive_int, pages)):
                raise ConfigError("Documento, tipo o número de página inválido.")
            filename = Path(entry["file"])
            if filename.is_absolute() or filename.suffix.lower() != ".pdf":
                raise ConfigError("Cada documento requiere una ruta PDF relativa.")
            docs.append(Document(key, f"D{i:02}", local_path(inputs / filename, inputs),
                                 kind, tuple(sorted(set(pages))), case))
        if not docs or len({doc.key for doc in docs}) != len(docs):
            raise ConfigError("Debe haber documentos con claves únicas.")
        return Settings(data["dataset"], dpi, tess["languages"], tess["page_psm"],
                        tess["region_psm"], threads, tuple(docs),
                        mkldnn, unclip_ratio, limit_side_len)
    except (KeyError, TypeError, AttributeError):
        raise ConfigError("La configuración del benchmark tiene campos inválidos.") from None


def reference_text(value, allow_empty=False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()) or EDITORIAL.search(value):
        raise ConfigError("La referencia validada debe contener solo transcripción literal.")
    return value


def table_cells(entries, roi: BBox) -> tuple[Cell, ...]:
    cells = []
    for entry in entries:
        row, column, bbox = entry["row"], entry["column"], bounds(entry["bbox"])
        if not positive_int(row) or not positive_int(column):
            raise ConfigError("Fila y columna deben ser enteros positivos.")
        if not (roi[0] <= bbox[0] < bbox[2] <= roi[2] and roi[1] <= bbox[1] < bbox[3] <= roi[3]):
            raise ConfigError("La celda debe quedar dentro de la región de tabla.")
        if any((row, column) == (cell.row, cell.column) or overlaps(bbox, cell.bbox) for cell in cells):
            raise ConfigError("Las celdas validadas requieren claves distintas y cajas disjuntas.")
        cells.append(Cell(row, column, bbox, reference_text(entry["text"], allow_empty=True)))
    if not cells:
        raise ConfigError("Una tabla validada requiere al menos una celda validada.")
    return tuple(cells)


def load_regions(path: Path | None, docs: tuple[Document, ...]) -> list[Region]:
    if path is None:
        return []
    return parse_regions(read_json(path), docs)


def parse_regions(data, docs: tuple[Document, ...]) -> list[Region]:
    regions = []
    allowed = {(doc.key, page) for doc in docs for page in doc.pages}
    used = set()
    try:
        if data["version"] != 1 or not isinstance(data["regions"], list):
            raise ConfigError("Formato de anotaciones desconocido.")
        for i, entry in enumerate(data["regions"], 1):
            doc, page, key = entry["document"], entry["page"], entry["id"]
            kind, status, roi = entry["kind"], entry["status"], bounds(entry["bbox"])
            if not positive_int(page) or (doc, page) not in allowed or not valid_key(key):
                raise ConfigError("Una región referencia una página o una clave inválida.")
            if (doc, page, key) in used or kind not in ROI_KINDS:
                raise ConfigError("Tipo de región inválido o clave repetida en la página.")
            used.add((doc, page, key))
            if status not in {"validada", "pendiente", "excluida", REVIEW_STATUS}:
                raise ConfigError("El estado de una región es inválido.")
            reason = entry.get("reason")
            if status == "excluida" and reason not in EXCLUSION_REASONS:
                raise ConfigError("La exclusión requiere un motivo reconocido.")
            if status == REVIEW_STATUS and reason != "ilegible":
                raise ConfigError("Ilegible · revisar requiere el motivo ilegible.")
            values = {}
            if status == "validada":
                if kind == "tabla":
                    values["cells"] = table_cells(entry["cells"], roi)
                elif kind == "casilla":
                    values["checkbox"] = entry["state"]
                    if values["checkbox"] not in {"marcada", "sin_marcar"}:
                        raise ConfigError("Solo se puntúan casillas de estado inequívoco.")
                else:
                    values["text"] = reference_text(entry["text"])
            regions.append(Region(doc, page, key, f"R{i:03}", kind, roi, status,
                                  reason if status in {"excluida", REVIEW_STATUS} else None, **values))
    except (KeyError, TypeError, AttributeError):
        raise ConfigError("Las anotaciones contienen campos inválidos.") from None
    for region in regions:
        if region.status not in {"excluida", "validada"}:
            continue
        for excluded in regions:
            if (region.document, region.page) != (excluded.document, excluded.page):
                continue
            if region.status != "validada" or excluded.status != "excluida":
                continue
            scored_boxes = [cell.bbox for cell in region.cells] if region.cells else [region.bbox]
            if any(overlaps(box, excluded.bbox) for box in scored_boxes):
                raise ConfigError("Una referencia validada se solapa con una exclusión.")
    return regions
