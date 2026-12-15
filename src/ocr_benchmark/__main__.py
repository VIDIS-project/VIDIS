"""CLI del benchmark CU-04."""

import argparse
import re
import shutil
import subprocess
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

import pymupdf

from .config import (
    DATA, ROOT, WORK, ConfigError, load_config, load_regions, local_path,
    valid_key, validate_dpi, validate_paddle_options, validate_psm,
)
from .engines import ENGINES
from .paddle_adapter import WORKER
from .pdf import EngineError, draw_grid, open_pdf, render
from .report import export
from .runner import PADDLE, PROCESSED, build_jobs, run, system_metadata

DEMO = ROOT / "demo" / "ocr_benchmark"
RESULTS = WORK / "resultados"


def run_directory(base, name=None):
    if name is None:
        name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    if not valid_key(name):
        raise ConfigError("El nombre de ejecución admite letras ASCII, números, guiones y guiones bajos.")
    target = local_path(base / name, base)
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    return target


def model_options(parser):
    parser.add_argument("--models", type=Path, default=WORK / "modelos",
                        help="Caché PaddleX con los pesos locales")
    parser.add_argument("--paddle-python", type=Path, default=WORK / "paddle" / "bin" / "python")
    parser.add_argument("--vl-python", type=Path, help="Intérprete separado para PaddleOCR-VL")


def setup_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", type=Path, default=DEMO / "clinico.json")
    common.add_argument("--input-dir", type=Path, default=WORK / "paginas")
    common.add_argument("--annotations", type=Path)
    commands.add_parser("docs", parents=[common], help="Listar recortes y páginas de una muestra local")
    benchmark = commands.add_parser("run", parents=[common], help="Ejecutar y generar métricas e informe")
    benchmark.add_argument("--engine", choices=("all", *ENGINES), action="append")
    benchmark.add_argument("--case", action="append",
                           help="Muestra clínica en la configuración (p. ej. M1, M2, M3, M4, M5)")
    benchmark.add_argument("--document", "--doc", dest="document", action="append",
                           help="Clave del extracto o documento en la configuración")
    benchmark.add_argument("--page", type=int, action="append", help="Número de página física")
    benchmark.add_argument("--region", action="append", help="Clave de la ROI. Omite la página completa")
    benchmark.add_argument("--page-only", action="store_true",
                           help="Ejecutar solo página completa y puntuar por proyección las ROI validadas")
    benchmark.add_argument("--dpi", type=int, help="Sobrescribir DPI de renderizado (72–600)")
    benchmark.add_argument("--page-psm", type=int, help="Sobrescribir PSM de página en Tesseract")
    benchmark.add_argument("--det-unclip-ratio", type=float,
                           help="Margen de expansión del detector PP-OCRv6 (0.5–5.0, por defecto 1.5)")
    benchmark.add_argument("--det-limit-side-len", type=int,
                           help="Lado máximo de detección PP-OCRv6 en píxeles (320–8192)")
    benchmark.add_argument("--mkldnn", action=argparse.BooleanOptionalAction, default=None,
                           help="Activar o desactivar MKL-DNN en CPU para Paddle")
    benchmark.add_argument("--device", choices=("cpu", "gpu", "auto"), default="cpu",
                           help="Dispositivo para Paddle. Las baselines usan CPU")
    benchmark.add_argument("--vl-device", choices=("cpu", "gpu", "auto"), help="Dispositivo específico para VL")
    benchmark.add_argument("--repeats", type=int, default=1)
    benchmark.add_argument("--timeout", type=int, default=180, help="Límite de inferencia en segundos")
    benchmark.add_argument("--init-timeout", type=int, default=180, help="Límite de inicialización Paddle")
    benchmark.add_argument("--run-name", help="Subdirectorio nuevo dentro de resultados")
    benchmark.add_argument("--save-extractions", action="store_true", help="Guardar texto y bloques en JSONL local")
    model_options(benchmark)

    preview = commands.add_parser("preview", parents=[common], help="Generar cuadrícula PDF y recortes locales")
    preview.add_argument("--document", "--doc", dest="document", required=True)
    preview.add_argument("--page", type=int, default=1)
    preview.add_argument("--step", type=int, default=10, choices=(5, 10, 20, 25))
    preview.add_argument("--crops", action="store_true", help="Exportar PNG de ROI no excluidas")
    preview.add_argument("--run-name")

    editor = commands.add_parser("annotate", parents=[common], help="Anotar rectángulos en una ventana local")
    editor.add_argument("--document", "--doc", dest="document", required=True)
    editor.add_argument("--page", type=int, default=1)

    material = commands.add_parser("importar", help="Copiar TXT auxiliares de un ZIP local")
    material.add_argument("source", type=Path)
    material.add_argument("--run-name")

    weights = commands.add_parser("prepare-models", help="Descargar pesos públicos sin abrir documentos")
    weights.add_argument("--engine", required=True, choices=sorted(PADDLE))
    model_options(weights)
    return parser


def read_config(args):
    sample = args.config.stem if re.fullmatch(r"M[1-5]\.json", args.config.name) else None
    if sample and not args.config.is_file():
        raise ConfigError(f"La muestra {sample} no está configurada: falta {args.config}.")
    inputs = local_path(args.input_dir)
    settings = load_config(args.config, inputs)
    if sample:
        wrong = {doc.case for doc in settings.documents if doc.case != sample}
        if wrong:
            found = ", ".join(sorted(str(value) for value in wrong))
            raise ConfigError(f"La configuración de {sample} contiene recortes de otra muestra ({found}).")
        missing = [doc.key for doc in settings.documents if not doc.path.is_file()]
        if missing:
            raise ConfigError(f"Falta el PDF local del recorte {missing[0]} de {sample}.")
    return settings


def docs(args):
    settings = read_config(args)
    for doc in settings.documents:
        print(f"{doc.key:22} pages={','.join(map(str, doc.pages))} kind={doc.kind}")
    return 0


def read_settings(args):
    settings = read_config(args)
    dpi = validate_dpi(args.dpi) if getattr(args, "dpi", None) is not None else settings.dpi
    page_psm = (validate_psm(args.page_psm)
                if getattr(args, "page_psm", None) is not None else settings.tesseract_page_psm)
    mkldnn = settings.paddle_mkldnn if getattr(args, "mkldnn", None) is None else args.mkldnn
    unclip = (settings.paddle_det_unclip_ratio
              if getattr(args, "det_unclip_ratio", None) is None else args.det_unclip_ratio)
    limit_side = (settings.paddle_det_limit_side_len
                  if getattr(args, "det_limit_side_len", None) is None else args.det_limit_side_len)
    mkldnn, unclip, limit_side = validate_paddle_options(mkldnn, unclip, limit_side)
    settings = replace(
        settings, dpi=dpi, tesseract_page_psm=page_psm, paddle_mkldnn=mkldnn,
        paddle_det_unclip_ratio=unclip, paddle_det_limit_side_len=limit_side,
    )
    annotations = local_path(args.annotations) if args.annotations else None
    if args.annotations and args.config.stem in {f"M{i}" for i in range(1, 6)} and not annotations.is_file():
        raise ConfigError(f"La muestra {args.config.stem} no tiene referencias locales: falta {args.annotations}.")
    regions = load_regions(annotations, settings.documents)
    return settings, regions


def benchmark(args):
    if min(args.repeats, args.timeout, args.init_timeout) < 1:
        raise ConfigError("Repeticiones y tiempos límite deben ser positivos.")
    if args.region and args.page_only:
        raise ConfigError("No se puede combinar --region con --page-only.")
    settings, regions = read_settings(args)
    documents = settings.documents
    if args.case:
        available_cases = {doc.case for doc in documents if doc.case is not None}
        if set(args.case) - available_cases:
            raise ConfigError("Alguna muestra (--case) seleccionada no figura en la configuración.")
        documents = tuple(doc for doc in documents if doc.case in args.case)
    documents = tuple(doc for doc in documents if not args.document or doc.key in args.document)
    if args.document and set(args.document) - {doc.key for doc in documents}:
        raise ConfigError("Algún documento seleccionado no figura en la configuración.")
    if args.page:
        if set(args.page) - {page for doc in documents for page in doc.pages}:
            raise ConfigError("Alguna página seleccionada no figura en los documentos elegidos.")
        documents = tuple(replace(doc, pages=tuple(page for page in doc.pages if page in args.page))
                          for doc in documents)
    jobs = build_jobs(documents, regions, args.region, page_only=args.page_only)
    if args.region and set(args.region) - {job.region.key for job in jobs}:
        raise ConfigError("Alguna ROI seleccionada no está anotada en las páginas elegidas.")
    if not jobs:
        raise ConfigError("La selección no contiene páginas o regiones.")
    args.engines = ENGINES if not args.engine or "all" in args.engine else tuple(dict.fromkeys(args.engine))
    args.models = args.models.resolve()
    directory = run_directory(RESULTS, args.run_name)
    context = ((directory / "extracciones.jsonl").open("x", encoding="utf-8")
               if args.save_extractions else nullcontext())
    with context as raw:
        motors, rows = run(settings, jobs, args, raw)
    export(directory, settings, jobs, motors, rows, args, system_metadata())
    print(f"Informe local en {directory.relative_to(ROOT) / 'conclusiones.md'}")
    return 0 if any(row["status"] == PROCESSED for row in rows) else 1


def preview(args):
    settings, regions = read_settings(args)
    doc = next((item for item in settings.documents if item.key == args.document), None)
    if doc is None or args.page not in doc.pages:
        raise ConfigError("La selección no figura en la configuración.")
    selected = [r for r in regions if r.document == doc.key and r.page == args.page]
    mask = tuple(r.bbox for r in selected if r.status == "excluida")
    with open_pdf(doc.path) as document:
        if args.page > document.page_count:
            raise ConfigError("Página física fuera de rango.")
        directory = run_directory(WORK / "vistas", args.run_name)
        page = document[args.page - 1]
        draw_grid(page, selected, args.step, directory / "cuadricula.pdf")
        if args.crops:
            for region in selected:
                if region.status != "excluida":
                    (directory / f"{region.label}.png").write_bytes(
                        render(page, region.bbox, settings.dpi, mask).png())
    print(f"Vista local en {directory.relative_to(ROOT)}")
    return 0


def annotate(args):
    from .annotate import open_editor

    settings = read_config(args)
    doc = next((item for item in settings.documents if item.key == args.document), None)
    if doc is None or args.page not in doc.pages:
        raise ConfigError("La selección no figura en la configuración.")
    annotations = local_path(args.annotations or WORK / "anotaciones.json")
    if args.config.stem in {f"M{i}" for i in range(1, 6)} and not annotations.is_file():
        raise ConfigError(f"La muestra {args.config.stem} no tiene anotaciones locales: falta {annotations}.")
    open_editor(doc, args.page, annotations, settings.documents)
    return 0


def import_material(args):
    source = local_path(args.source)
    with ZipFile(source) as archive:
        items = [item for item in archive.infolist() if not item.is_dir()
                 and PurePosixPath(item.filename).suffix.lower() == ".txt"
                 and "__MACOSX" not in PurePosixPath(item.filename).parts]
        if not items or sum(item.file_size for item in items) > 20 * 1024 ** 2:
            raise ConfigError("El ZIP debe contener TXT de hasta 20 MiB en conjunto.")
        directory = run_directory(WORK / "auxiliar", args.run_name)
        for index, item in enumerate(items, 1):
            name = PurePosixPath(item.filename).name.replace("\\", "_")
            with archive.open(item) as inp, (directory / f"{index:02}_{name}").open("xb") as out:
                shutil.copyfileobj(inp, out)
    print(f"Importados {len(items)} TXT auxiliares en {directory.relative_to(ROOT)}. Referencias pendientes de validar.")
    return 0


def prepare_models(args):
    python = (args.vl_python or args.paddle_python) if args.engine == "paddleocr-vl" else args.paddle_python
    models = local_path(args.models)
    subprocess.run([str(python.absolute()), str(WORKER), "prepare", args.engine, str(models)],
                   check=True, timeout=3600)
    print("Pesos públicos preparados para el uso local.")
    return 0


def main(argv=None):
    args = setup_parser().parse_args(argv)
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    handlers = {"docs": docs, "run": benchmark, "preview": preview, "annotate": annotate, "importar": import_material,
                "prepare-models": prepare_models}
    try:
        return handlers[args.command](args)
    except (ConfigError, EngineError) as exc:
        print(f"Error: {exc}")
    except (OSError, BadZipFile, subprocess.SubprocessError):
        print("Error de acceso local, descarga o escritura. Compruebe rutas, permisos y nombre de ejecución.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
