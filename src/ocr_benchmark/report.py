"""Exportación de métricas y generación del informe a partir de la ejecución."""

import csv
import json
import statistics
from collections import Counter
from datetime import datetime, timezone

from .metrics import combined_scores
from .runner import PROCESSED

EXPERIMENTS = {
    "digital": "A · Texto digital",
    "impreso": "B · Impreso escaneado",
    "formulario": "C · Formularios",
    "manuscrito": "D · Manuscritos",
    "tabla": "E · Tablas",
    "mixto": "F · Páginas mixtas",
    "casilla": "C · Casillas",
}


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def summarize(rows):
    processed = [row for row in rows if row["status"] == PROCESSED]
    text = [row for row in processed if "cer" in row]
    tables = [row for row in processed if "cells" in row]
    cells = [cell for table in tables for cell in table["cells"]]
    boxes = [row for row in processed if "checkbox_decided" in row]
    cer, wer = combined_scores(text)
    cell_cer, cell_wer = combined_scores(cells)
    projected = [
        {"char_errors": item["page_char_errors"], "ref_chars": item["page_ref_chars"],
         "word_errors": item["page_word_errors"], "ref_words": item["page_ref_words"],
         "partial": item["page_partial_blocks"]}
        for row in processed if row["region"] is None
        for item in row.get("page_projection", ())
    ]
    page_cer, page_wer = combined_scores(projected)
    decided = sum(row["checkbox_decided"] for row in boxes)
    correct = sum(row["checkbox_correct"] for row in boxes)
    page_times = [row["median_seconds"] for row in processed if row["region"] is None]
    roi_times = [row["median_seconds"] for row in processed if row["region"] is not None]
    return {
        "pages_ok": len(page_times), "regions_ok": len(roi_times),
        "validated_regions": sum(row["reference"] == "validada" for row in rows),
        "scored_regions": len(text) + len(tables) + len(boxes),
        "text_regions": len(text), "ref_chars": sum(row["ref_chars"] for row in text),
        "ref_words": sum(row["ref_words"] for row in text), "cer": cer, "wer": wer,
        "page_text_regions": len(projected),
        "page_ref_chars": sum(item["ref_chars"] for item in projected),
        "page_ref_words": sum(item["ref_words"] for item in projected),
        "page_cer": page_cer, "page_wer": page_wer,
        "page_partial_blocks": sum(item["partial"] for item in projected),
        "page_median_seconds": statistics.median(page_times) if page_times else None,
        "region_median_seconds": statistics.median(roi_times) if roi_times else None,
        "tables_scored": len(tables), "cells_total": len(cells),
        "cells_exact": sum(cell["exact"] for cell in cells),
        "cells_cer": cell_cer, "cells_wer": cell_wer,
        "table_unassigned_blocks": sum(row["unassigned_blocks"] for row in tables),
        "table_shape_exact": sum(row["table_shape_exact"] is True for row in tables),
        "table_shape_evaluated": sum(row["table_shape_exact"] is not None for row in tables),
        "checkbox_total": len(boxes), "checkbox_decided": decided, "checkbox_correct": correct,
        "checkbox_accuracy_decided": ratio(correct, decided),
        "checkbox_accuracy_all": ratio(correct, len(boxes)),
        "blocks": sum(row["blocks"] for row in processed),
        "located_blocks": sum(row["located_blocks"] for row in processed),
        "routes": dict(Counter(row["route"] for row in processed)),
    }


def experiment_tags(row):
    primary = row["kind"] if row["kind"] in EXPERIMENTS else row["document_kind"]
    if primary == "impreso" and row["document_kind"] == "formulario":
        return (primary, "formulario")
    return (primary,)


def same_regions(rows, group, first, second):
    candidates = {first: {}, second: {}}
    for row in rows:
        if "cer" in row and row["engine"] in candidates and group in experiment_tags(row):
            key = row["document"], row["page"], row["region"]
            candidates[row["engine"]][key] = row
    shared = sorted(candidates[first].keys() & candidates[second].keys())
    return tuple(summarize([candidates[engine][key] for key in shared])
                 for engine in (first, second))


def pct(value):
    return "—" if value is None else f"{value:.2%}"


def seconds(value):
    return "—" if value is None else f"{value:.4f}"


def report(data):
    rows, motors, groups = data["measurements"], data["motors"], data["experiments"]
    settings, system = data["settings"], data["system"]
    lines = [
        "# Benchmark de lectura PDF para DOC-001",
        "",
        f"Ejecución UTC {data['created_at']}. Conjunto {settings['dataset']}.",
        "",
        "## Objetivo y metodología",
        "",
        "Comparar extracción digital, OCR local y enrutamiento híbrido con procedencia por página y bloque. "
        "Los motores OCR reciben el mismo recorte relativo a la página visible y la misma resolución inicial. "
        "El híbrido puede recortar de nuevo las imágenes que decide procesar. "
        "El remuestreo interno depende del motor. Las exclusiones anotadas se enmascaran. "
        "Las páginas completas aportan tiempo y cobertura de extracción. CER y WER requieren una ROI "
        "con transcripción literal validada e independiente de la salida medida. "
        "VL usa su modo de tabla sobre las ROI de este tipo.",
        "",
        "CER y WER usan distancia de edición con Unicode NFC y espacios colapsados. "
        "Se conservan mayúsculas, acentos, puntuación y orden. El agregado divide la suma de ediciones "
        "por la suma de caracteres o palabras de referencia. Los grupos pueden tener distinta cobertura.",
        "",
        f"Resolución {settings['dpi']} DPI. {settings['repeats']} repeticiones solicitadas, "
        "con mediana y desviación típica muestral por entrada en JSON y CSV. "
        "El tiempo incluye render, transferencia local e inferencia cuando proceden. "
        "La apertura del PDF se registra aparte. La salida de la primera repetición se puntúa.",
        "",
        "## Entorno y configuración",
        "",
        f"- Sistema {system['system']}, Python {system['python']}, PyMuPDF {system['pymupdf']}, MuPDF {system['mupdf']}.",
        f"- CPU {system['cpu']}, {system['cpu_logical']} procesadores lógicos, RAM visible {system['ram_gib']} GiB.",
        f"- Configuración de Tesseract `{settings['tesseract_languages']}`, "
        f"PSM {settings['tesseract_page_psm']} para páginas y {settings['tesseract_region_psm']} para regiones. "
        f"Hilos CPU configurados {settings['cpu_threads']}.",
        f"- Dispositivo Paddle solicitado `{settings['device']}` y VL `{settings['vl_device']}`. "
        f"Límites por llamada {settings['timeout']} s e inicio Paddle {settings['init_timeout']} s.",
    ]
    if system["gpus"]:
        lines.extend(f"- GPU {gpu['name']}, {gpu['vram_mib']} MiB, controlador {gpu['driver']}."
                     for gpu in system["gpus"])
    else:
        lines.append("- Información de GPU no disponible mediante NVIDIA SMI.")
    lines += ["", "| Motor | Estado | Inicio (s) | Calentamiento (s) | Pico asignador GPU (MiB) |",
              "| --- | --- | ---: | ---: | ---: |"]
    for motor in motors:
        lines.append(f"| {motor['engine']} | {motor['status']} | "
                     f"{seconds(motor.get('initialization_seconds'))} | "
                     f"{seconds(motor.get('warmup_seconds'))} | "
                     f"{seconds(motor.get('gpu_allocator_peak_mib'))} |")
    for motor in motors:
        details = [(key, value) for key, value in motor.items() if key in {
            "device", "modelos", "modelo", "paddle", "paddleocr", "paddlex", "tesseract",
            "python", "mkldnn", "det_unclip_ratio", "det_limit_side_len", "cuda", "protobuf", "sentencepiece"}]
        if details:
            lines.append(f"\n- **{motor['engine']}** " + ", ".join(f"{key} `{value}`" for key, value in details) + ".")
    lines += ["", "El pico corresponde al asignador Paddle desde el arranque cuando la API lo expone. "
              "Las huellas de los modelos Paddle y los datos de idioma de Tesseract disponibles figuran en JSON.",
              "", "## Muestra", "",
              "| Documento | Tipo | Páginas físicas | ROI validadas | Pendientes | Ilegibles · revisar | Excluidas |",
              "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
    for document in data["documents"]:
        counts = Counter(job["reference"] for job in data["jobs"] if job["document"] == document["id"])
        lines.append(f"| {document['id']} | {document['kind']} | "
                     f"{', '.join(map(str, document['pages']))} | "
                     f"{counts['validada']} | {counts['pendiente']} | "
                     f"{counts['ilegible_revisar']} | {counts['excluida']} |")
    for job in data["jobs"]:
        if job["region"] is not None:
            reason = f" ({job['exclusion']})" if job["exclusion"] else ""
            lines.append(f"\n- {job['document']} p. {job['page']} · {job['region']} · "
                         f"{job['kind']} · {job['reference']}{reason}.")
    lines += ["", "## Comparación global", "",
              "| Motor | ROI puntuadas / validadas | ROI texto | Car. / palabras ref. | CER | WER | Mediana pág. (s) | Mediana ROI (s) |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for engine, item in data["summary"].items():
        lines.append(f"| {engine} | {item['scored_regions']}/{item['validated_regions']} | {item['text_regions']} | "
                     f"{item['ref_chars']}/{item['ref_words']} | {pct(item['cer'])} | {pct(item['wer'])} | "
                     f"{seconds(item['page_median_seconds'])} | {seconds(item['region_median_seconds'])} |")
    if any(item.get("page_text_regions") for item in data["summary"].values()):
        lines += [
            "",
            "### Proyección desde página completa",
            "",
            "| Motor | ROI texto proyectadas | Car. / palabras ref. | CER pág. | WER pág. | Bloques parciales | Mediana pág. (s) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for engine, item in data["summary"].items():
            lines.append(
                f"| {engine} | {item['page_text_regions']} | "
                f"{item['page_ref_chars']}/{item['page_ref_words']} | "
                f"{pct(item['page_cer'])} | {pct(item['page_wer'])} | "
                f"{item['page_partial_blocks']} | {seconds(item['page_median_seconds'])} |"
            )
    if not any(item["scored_regions"] or item.get("page_text_regions") for item in data["summary"].values()):
        lines += ["", "**Métricas de precisión pendientes.** Ningún motor obtuvo una predicción "
                  "puntuable frente a una referencia validada."]
    lines += ["", "## Resultados por tipo", ""]
    for group, title in EXPERIMENTS.items():
        lines += [f"### {title}", ""]
        if group == "mixto":
            routes = data["summary"].get("hibrido", {}).get("routes", {})
            if routes:
                counts = ", ".join(f"{route} {count}" for route, count in routes.items())
                lines.extend([f"Rutas del híbrido en páginas y ROI de toda la muestra. {counts}.", ""])
        if group not in groups:
            lines += ["Sin entradas de este tipo seleccionadas.", ""]
            continue
        for engine, item in groups[group].items():
            line = (f"- **{engine}** {item['pages_ok']} páginas y {item['regions_ok']} ROI procesadas. "
                    f"{item['scored_regions']}/{item['validated_regions']} ROI puntuadas. "
                    f"{item['located_blocks']}/{item['blocks']} bloques localizados.")
            if item["text_regions"]:
                line += f" CER {pct(item['cer'])} y WER {pct(item['wer'])} en {item['text_regions']} ROI."
            if item["cells_total"]:
                line += (f" Celdas en posición exactas {item['cells_exact']}/{item['cells_total']}, "
                         f"CER de celda {pct(item['cells_cer'])}, WER de celda {pct(item['cells_wer'])}, "
                         f"{item['table_unassigned_blocks']} bloques o celdas sin asignación.")
                if item["table_shape_evaluated"]:
                    line += (f" Forma de cuadrícula exacta "
                             f"{item['table_shape_exact']}/{item['table_shape_evaluated']}.")
            if item["checkbox_total"]:
                line += (f" Decisiones correctas {item['checkbox_correct']}/{item['checkbox_total']}, "
                         f"abstenciones {item['checkbox_total'] - item['checkbox_decided']}, "
                         f"exactitud entre respuestas decididas {pct(item['checkbox_accuracy_decided'])}.")
            if group == "mixto" and item["routes"]:
                line += " Rutas " + ", ".join(f"{name} {n}" for name, n in item["routes"].items()) + "."
            lines.append(line)
        lines.append("")
    lines += ["## Incidencias y límites de lectura", ""]
    reasons = Counter((row["engine"], reason) for row in rows for reason in
                      ([row["reason"]] if "reason" in row else []) + row.get("warnings", [])
                      + ([row["score_note"]] if "score_note" in row else []))
    for motor in motors:
        if "reason" in motor:
            reasons.setdefault((motor["engine"], motor["reason"]), 0)
        if "failed_stage" in motor:
            lines.append(f"- **{motor['engine']}** Fallo en {motor['failed_stage']} tras "
                         f"{seconds(motor['failed_stage_seconds'])} s.")
    if reasons:
        lines.extend(f"- **{engine}** {reason}. Entradas afectadas {count}."
                     for (engine, reason), count in sorted(reasons.items()))
    else:
        lines.append("Los adaptadores completaron las entradas aplicables sin incidencias registradas.")
    lines += ["", "## Comparación pareada y propuesta para DOC-001", ""]
    recommendations = []
    for group, title in EXPERIMENTS.items():
        if group == "digital":
            baseline, competitors = "pymupdf", ("hibrido",)
        elif group == "mixto":
            baseline, competitors = "pymupdf", ("hibrido", "tesseract")
        elif group in {"impreso", "formulario", "manuscrito"}:
            baseline, competitors = "tesseract", ("pp-ocrv6", "paddleocr-vl")
        else:
            continue
        for alternative in competitors:
            first, second = same_regions(rows, group, baseline, alternative)
            if not first["text_regions"]:
                continue
            lines.append(f"- {title}. {first['text_regions']} ROI comunes. "
                         f"{baseline} CER {pct(first['cer'])}, WER {pct(first['wer'])}, "
                         f"mediana {seconds(first['region_median_seconds'])} s. "
                         f"{alternative} CER {pct(second['cer'])}, WER {pct(second['wer'])}, "
                         f"mediana {seconds(second['region_median_seconds'])} s.")
            if group == "mixto" and alternative == "hibrido" and second["cer"] < first["cer"]:
                recommendations.append("El híbrido redujo el CER frente a la lectura digital en las ROI mixtas comunes. "
                                       "Conviene ampliar la prueba de trazabilidad y duplicados antes de adoptarlo.")
            if group == "impreso":
                if second["cer"] < first["cer"] and second["wer"] <= first["wer"]:
                    recommendations.append(f"{alternative} merece ampliación de la evaluación de texto impreso "
                                           "por los resultados pareados de esta ejecución.")
                else:
                    recommendations.append(f"La comparación de impreso no justifica sustituir Tesseract por {alternative}.")
    if data["summary"].get("pymupdf", {}).get("located_blocks"):
        recommendations.append("PyMuPDF es candidato para lectura de la capa digital. Comparar el orden y los "
                               "caracteres especiales con transcripciones independientes antes de fijar la estrategia.")
    if data["summary"].get("tesseract", {}).get("pages_ok"):
        recommendations.append("Mantener Tesseract como referencia CPU para el coste de OCR.")
    if not recommendations:
        recommendations.append("La ejecución carece de evidencia suficiente para priorizar un motor para DOC-001.")
    lines += [""] + [f"- {item}" for item in recommendations]
    lines += [f"- {motor['engine']} queda fuera de la recomendación empírica por esta ejecución. "
              f"{motor['reason']}." for motor in motors if motor["status"] != PROCESSED]
    lines += ["", "## Limitaciones y siguiente evaluación", "",
              "La muestra es descriptiva. Cuatro páginas no permiten estimar precisión clínica general. "
              "Separar manuscritos, etiquetas, casillas y tablas limita la extrapolación entre tareas. "
              "Las casillas inferidas por densidad de tinta requieren revisión humana y pueden quedar indeterminadas. "
              "Los gráficos quedan fuera de la puntuación, igual que las zonas ilegibles, ocultas, ambiguas "
              "o sin referencia. El orden digital es heurístico, y detectar una capa invisible u ocultación rectangular "
              "no cubre todas las formas de ocultación. En tablas, la proyección usa geometría anotada y puede "
              "perder líneas multicelda. En páginas mixtas, la deduplicación depende de posición y coincidencia textual. "
              "Ampliar referencias independientes, idiomas, diseños y degradaciones antes de cerrar el ADR.", ""]
    if settings["dataset"] == "sintetico":
        lines += ["Las fixtures sintéticas comprueban el flujo y permiten comparar comportamientos en casos "
                  "controlados. La evaluación clínica permanece pendiente.", ""]
    return "\n".join(lines)


def export(directory, settings, jobs, motors, rows, options, system):
    summary = {}
    experiments = {}
    documents = []
    for job in jobs:
        if not any(item["id"] == job.document.label for item in documents):
            documents.append({"id": job.document.label, "kind": job.document.kind, "pages": []})
        item = next(item for item in documents if item["id"] == job.document.label)
        if job.page not in item["pages"]:
            item["pages"].append(job.page)
    per_document = {}
    for motor in motors:
        engine = motor["engine"]
        subset = [row for row in rows if row["engine"] == engine]
        summary[engine] = summarize(subset)
        per_document[engine] = {doc["id"]: summarize([row for row in subset if row["document"] == doc["id"]])
                                for doc in documents}
        for kind in dict.fromkeys(kind for row in subset for kind in experiment_tags(row)):
            experiments.setdefault(kind, {})[engine] = summarize(
                [row for row in subset if kind in experiment_tags(row)])
    data = {
        "schema": 1, "created_at": datetime.now(timezone.utc).isoformat(),
        "settings": {"dataset": settings.dataset, "dpi": settings.dpi,
                     "tesseract_languages": settings.tesseract_languages,
                     "tesseract_page_psm": settings.tesseract_page_psm,
                     "tesseract_region_psm": settings.tesseract_region_psm,
                     "paddle_mkldnn": settings.paddle_mkldnn,
                     "paddle_det_unclip_ratio": settings.paddle_det_unclip_ratio,
                     "paddle_det_limit_side_len": settings.paddle_det_limit_side_len,
                     "cpu_threads": settings.cpu_threads, "repeats": options.repeats,
                     "timeout": options.timeout, "init_timeout": options.init_timeout,
                     "device": options.device, "vl_device": options.vl_device or options.device},
        "system": system, "motors": motors, "documents": documents,
        "jobs": [job.public() for job in jobs], "measurements": rows,
        "summary": summary, "by_document": per_document, "experiments": experiments,
    }
    with (directory / "metricas.json").open("x", encoding="utf-8") as target:
        json.dump(data, target, ensure_ascii=False, indent=2, allow_nan=False)
    columns = list(dict.fromkeys(
        ["document", "document_kind", "page", "region", "kind", "reference", "exclusion",
         "engine", "status", "reason", "seconds", "cer", "wer"]
        + [key for row in rows for key in row]
    ))
    with (directory / "metricas.csv").open("x", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict))
                             else value for key, value in row.items()})
    with (directory / "conclusiones.md").open("x", encoding="utf-8") as target:
        target.write(report(data))
