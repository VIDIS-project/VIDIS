"""Ejecución por motor y consolidación de observaciones sin datos de entrada."""

import json
import os
import platform
import re
import statistics
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from time import perf_counter

import pymupdf

from .config import FULL_PAGE, Document, Region, Settings
from .engines import basic_engine
from .metrics import project_regions, score
from .paddle_adapter import paddle_engine
from .pdf import EngineError, open_pdf, warmup_pdf

PADDLE = {"pp-ocrv6", "paddleocr-vl"}
PROCESSED = "EJECUTADO"
SKIPPED = "NO EJECUTADO"


@dataclass(frozen=True)
class Job:
    document: Document
    page: int
    region: Region | None
    mask: tuple
    page_regions: tuple[Region, ...] = ()

    @property
    def kind(self):
        return self.region.kind if self.region else "pagina"

    def public(self):
        return {"document": self.document.label, "document_kind": self.document.kind,
                "page": self.page, "region": self.region.label if self.region else None,
                "kind": self.kind, "reference": self.region.status if self.region else "sin_referencia",
                "exclusion": self.region.reason if self.region else None}


def build_jobs(documents, regions, selected, *, page_only=False):
    jobs = []
    for document in documents:
        for page in document.pages:
            page_regions = [r for r in regions if r.document == document.key and r.page == page]
            mask = tuple(r.bbox for r in page_regions if r.status == "excluida")
            if not selected:
                jobs.append(Job(document, page, None, mask, tuple(page_regions)))
            if not page_only:
                for region in page_regions:
                    if not selected or region.key in selected:
                        jobs.append(Job(document, page, region, mask))
    return jobs


def system_metadata():
    cpu = platform.processor() or platform.machine()
    ram_gib = None
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as source:
            match = re.search(r"^model name\s*:\s*(.+)", source.read(), re.MULTILINE)
        if match:
            cpu = match[1]
        ram_gib = round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024 ** 3, 2)
    except (OSError, ValueError, AttributeError):
        pass
    gpu = []
    try:
        data = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
        for line in data.splitlines():
            name, mib, driver = (field.strip() for field in line.split(","))
            gpu.append({"name": name, "vram_mib": int(mib), "driver": driver})
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"system": f"{platform.system()} {platform.release()}", "python": platform.python_version(),
            "cpu": cpu, "cpu_logical": os.cpu_count(), "ram_gib": ram_gib, "gpus": gpu,
            "pymupdf": pymupdf.VersionBind, "mupdf": pymupdf.VersionFitz}


def elapsed(start):
    return perf_counter() - start


def run_job(name, engine, job, repeats, log_raw):
    start = perf_counter()
    times = []
    try:
        document = open_pdf(job.document.path)
        open_seconds = elapsed(start)
        with document:
            if job.page > document.page_count:
                raise EngineError("Página física fuera de rango")
            page = document[job.page - 1]
            box = job.region.bbox if job.region else FULL_PAGE
            for index in range(repeats):
                start = perf_counter()
                result = engine.extract(page, box, job.mask, job.kind)
                times.append(elapsed(start))
                if index == 0:
                    first = result
            if log_raw is not None:
                raw = {"engine": name, "document": job.document.key,
                       "page": job.page, "region": job.region.key if job.region else None,
                       "bbox": box, "text": first.text, **asdict(first)}
                log_raw.write(json.dumps(raw, ensure_ascii=False) + "\n")
                log_raw.flush()
            return ({"status": PROCESSED, "seconds": times, "open_seconds": open_seconds,
                     "median_seconds": statistics.median(times),
                     "stdev_seconds": statistics.stdev(times) if len(times) > 1 else None,
                     "blocks": len(first.blocks), "located_blocks": sum(
                         b.bbox[0] < b.bbox[2] and b.bbox[1] < b.bbox[3] for b in first.blocks),
                     "sources": dict(Counter(block.source for block in first.blocks)),
                     "route": first.route, "warnings": list(first.warnings),
                     "gpu_allocator_peak_mib": engine.metadata.get("gpu_allocator_peak_mib"),
                     **score(job.region, first)}, None, first)
    except EngineError as exc:
        return ({"status": "ERROR", "reason": str(exc), "seconds": times,
                 "failed_seconds": elapsed(start)}, str(exc) if exc.fatal else None, None)
    except (RuntimeError, ValueError, KeyError, TypeError, OSError):
        return ({"status": "ERROR", "reason": "Fallo de lectura, render, medición o escritura local",
                 "seconds": times, "failed_seconds": elapsed(start)}, None, None)


def run(settings: Settings, jobs: list[Job], options, raw):
    measurements = []
    motors = []
    for name in options.engines:
        compatible = [job for job in jobs if (job.kind == "casilla") == (name == "casillas")]
        metadata = {"engine": name}
        motors.append(metadata)
        if not any(job.public()["reference"] != "excluida" for job in compatible):
            metadata.update(status=SKIPPED, reason="No hay entradas seleccionadas compatibles")
            continue
        engine = None
        fatal = None
        stage = "inicio"
        start = perf_counter()
        try:
            if name in PADDLE:
                device, python = options.device, options.paddle_python
                if name == "paddleocr-vl":
                    device = options.vl_device or device
                    python = options.vl_python or python
                engine = paddle_engine(name, settings, device, python, options.models,
                                       options.timeout, options.init_timeout)
            else:
                engine = basic_engine(name, settings, options.timeout)
            metadata.update(engine.metadata)
            metadata["initialization_seconds"] = elapsed(start)
            stage = "calentamiento"
            start = perf_counter()
            if name != "casillas":
                with warmup_pdf() as warmup:
                    engine.extract(warmup[0], FULL_PAGE, (), "pagina")
                metadata["warmup_seconds"] = elapsed(start)
            metadata["status"] = PROCESSED
        except EngineError as exc:
            fatal = str(exc)
            metadata.update(status=SKIPPED, reason=fatal, failed_stage=stage,
                            failed_stage_seconds=elapsed(start))
        except (OSError, ValueError, RuntimeError, KeyError):
            fatal = "Error de inicialización o calentamiento del motor"
            metadata.update(status=SKIPPED, reason=fatal, failed_stage=stage,
                            failed_stage_seconds=elapsed(start))
        page_projections = {}
        try:
            for job in compatible:
                row = job.public() | {"engine": name}
                if row["reference"] == "excluida":
                    result = {"status": "EXCLUIDA"}
                elif name == "casillas" and row["reference"] != "validada":
                    result = {"status": SKIPPED, "reason": "Casilla pendiente de validación"}
                elif fatal:
                    result = {"status": SKIPPED, "reason": fatal}
                else:
                    result, fatal, first = run_job(name, engine, job, options.repeats, raw)
                    if result["status"] == PROCESSED and job.region is None and first is not None:
                        projected = project_regions(job.page_regions, first)
                        page_projections[(job.document.key, job.page)] = projected
                        if projected:
                            result["page_projection"] = list(projected.values())
                    elif result["status"] == PROCESSED and job.region is not None:
                        projected_roi = page_projections.get((job.document.key, job.page), {}).get(job.region.key)
                        if projected_roi is not None:
                            result.update({k: v for k, v in projected_roi.items() if k.startswith("page_")})
                measurements.append(row | result)
        finally:
            if engine is not None:
                if "gpu_allocator_peak_mib" in engine.metadata:
                    metadata["gpu_allocator_peak_mib"] = engine.metadata["gpu_allocator_peak_mib"]
                engine.close()
        if metadata["status"] == PROCESSED and not any(
            row["engine"] == name and row["status"] == PROCESSED for row in measurements
        ):
            metadata.update(status=SKIPPED, reason="Ninguna entrada se procesó correctamente")
    return motors, measurements
