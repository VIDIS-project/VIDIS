"""Interfaz común y motores CPU. Los motores Paddle usan el adaptador de proceso."""

import csv
import hashlib
import io
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import pymupdf

from .config import BBox, Settings, overlaps
from .pdf import Block, EngineError, Extraction, digital, fraction_inside, image_regions, render

ENGINES = ("pymupdf", "tesseract", "pp-ocrv6", "paddleocr-vl", "hibrido", "casillas")


@dataclass
class Engine:
    extract: Callable
    metadata: dict
    close: Callable = lambda: None


def tesseract(settings: Settings, timeout: float, *, executable: Path | None = None,
              tessdata_prefix: Path | None = None, library_path: Path | None = None,
              check_active: Callable[[], None] | None = None) -> Engine:
    executable = executable or shutil.which("tesseract")
    if executable is None or not Path(executable).is_file():
        raise EngineError("Tesseract no está instalado o no está en PATH")
    env = dict(os.environ, OMP_THREAD_LIMIT=str(settings.cpu_threads))
    if tessdata_prefix is not None:
        env["TESSDATA_PREFIX"] = str(tessdata_prefix)
    if library_path is not None:
        env["LD_LIBRARY_PATH"] = str(library_path) + (":" + env["LD_LIBRARY_PATH"]
                                                if env.get("LD_LIBRARY_PATH") else "")

    def command(*args, png=None):
        if check_active is not None:
            check_active()
        try:
            with (
                subprocess.Popen([executable, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, env=env) as process,
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="cu04-tesseract") as executor,
            ):
                deadline = monotonic() + timeout
                # Mantener una sola transferencia hasta EOF, aunque la tubería se llene.
                exchange = executor.submit(process.communicate, png)
                try:
                    while True:
                        if check_active is not None:
                            check_active()
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            raise EngineError("Tiempo límite de Tesseract superado")
                        try:
                            output, _ = exchange.result(timeout=min(remaining, 0.1) if check_active else remaining)
                            break
                        except TimeoutError:
                            continue
                except BaseException:
                    process.kill()
                    raise
                if process.returncode:
                    raise EngineError("Tesseract terminó con un error")
                return output.decode("utf-8")
        except TimeoutError:
            raise
        except (OSError, UnicodeError):
            raise EngineError("Tesseract terminó con un error") from None

    version = re.search(r"^tesseract (\S+)", command("--version"))
    language_lines = command("--list-langs").splitlines()
    languages = settings.tesseract_languages.split("+")
    missing = set(languages) - set(language_lines[1:])
    if missing:
        raise EngineError("Faltan datos de uno o más idiomas configurados en Tesseract")
    header = re.search(r'"([^"]+)"', language_lines[0]) if language_lines else None
    fingerprints = {}
    if header:
        try:
            for language in languages:
                path = Path(header[1]) / f"{language}.traineddata"
                if path.is_file():
                    with path.open("rb") as model:
                        fingerprints[language] = hashlib.file_digest(model, "sha256").hexdigest()
        except OSError:
            raise EngineError("No se pudieron leer los datos locales de Tesseract") from None

    def extract(page, box, exclusions, kind):
        raster = render(page, box, settings.dpi, exclusions)
        mode = settings.tesseract_page_psm if kind == "pagina" else settings.tesseract_region_psm
        output = command("stdin", "stdout", "-l", settings.tesseract_languages, "--psm",
                         str(mode), "--dpi", str(settings.dpi), "tsv", png=raster.png())
        blocks = []
        try:
            for row in csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE):
                if row["level"] == "5" and row["text"].strip():
                    x, y, width, height = (int(row[key]) for key in ("left", "top", "width", "height"))
                    box = (x, y, x + width, y + height)
                    line = ".".join(row[key] for key in ("block_num", "par_num", "line_num"))
                    blocks.append(Block(row["text"], raster.page_bbox(box), "tesseract", line,
                                        localized=raster.contains_bbox(box)))
        except (KeyError, TypeError, ValueError, AttributeError, csv.Error):
            raise EngineError("Tesseract devolvió una salida TSV inválida") from None
        return Extraction(tuple(blocks), route="ocr")

    return Engine(extract, {"device": "cpu", "tesseract": version[1] if version else None,
                            "traineddata_sha256": fingerprints})


def hybrid(settings: Settings, timeout: float) -> Engine:
    ocr = tesseract(settings, timeout)

    def extract(page, box, exclusions, kind):
        native = digital(page, box, exclusions)
        images = image_regions(page, box)
        if not native.blocks:
            recovered = ocr.extract(page, box, exclusions, kind)
            return Extraction(recovered.blocks, native.warnings, route="ocr")
        if not images:
            return native
        blocks = list(native.blocks)
        removed = 0
        for index, image in enumerate(images):
            recovered = ocr.extract(page, image, exclusions, kind)
            for block in recovered.blocks:
                if any(old.text == block.text
                       and fraction_inside(pymupdf.Rect(block.bbox), pymupdf.Rect(old.bbox)) > 0.5
                       and overlaps(old.bbox, block.bbox) for old in blocks):
                    removed += 1
                else:
                    blocks.append(Block(block.text, block.bbox, block.source,
                                        f"img{index}.{block.line}"))
        blocks.sort(key=lambda item: (round((item.bbox[1] + item.bbox[3]) / 2 / 0.015),
                                      item.bbox[0]))
        warnings = native.warnings + (("Coincidencias solapadas suprimidas",) if removed else ())
        return Extraction(tuple(blocks), warnings, route="mixto")

    return Engine(extract, ocr.metadata | {"digital": "PyMuPDF"})


def checkbox(page, box: BBox, exclusions: tuple[BBox, ...], dpi: int) -> Extraction:
    pix = render(page, box, dpi, exclusions).pixmap
    width, height = pix.width, pix.height
    state = "indeterminada"
    if min(width, height) >= 16 and 0.75 <= width / height <= 1.33:
        pixels = pix.samples_mv

        def dark_ratio(x0, y0, x1, y1):
            xs, ys = range(int(width * x0), int(width * x1)), range(int(height * y0), int(height * y1))
            dark = sum(pixels[y * pix.stride + x * 3] < 128
                       and pixels[y * pix.stride + x * 3 + 1] < 128
                       and pixels[y * pix.stride + x * 3 + 2] < 128 for y in ys for x in xs)
            return dark / (len(xs) * len(ys))

        borders = (dark_ratio(0, .20, .25, .80), dark_ratio(.75, .20, 1, .80),
                   dark_ratio(.20, 0, .80, .25), dark_ratio(.20, .75, .80, 1))
        if min(borders) >= .08:
            interior = dark_ratio(.25, .25, .75, .75)
            if interior <= .02:
                state = "sin_marcar"
            elif interior >= .13:
                state = "marcada"
    return Extraction(checkbox=state, route="tinta")


def basic_engine(name: str, settings: Settings, timeout: float) -> Engine:
    if name == "pymupdf":
        return Engine(lambda page, box, mask, kind: digital(page, box, mask),
                      {"device": "cpu", "pymupdf": pymupdf.VersionBind})
    if name == "tesseract":
        return tesseract(settings, timeout)
    if name == "hibrido":
        return hybrid(settings, timeout)
    if name == "casillas":
        return Engine(lambda page, box, mask, kind: checkbox(page, box, mask, settings.dpi),
                      {"device": "cpu", "modelo": "densidad de tinta v1"})
    raise ValueError("Motor básico desconocido")
