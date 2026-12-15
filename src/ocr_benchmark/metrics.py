"""Métricas por región con denominadores explícitos y sin texto en la salida."""

import unicodedata
from html.parser import HTMLParser

import pymupdf

from .config import Region, overlaps
from .pdf import Extraction, fraction_inside


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def edit_distance(reference, hypothesis) -> int:
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for i, expected in enumerate(reference, 1):
        current = [i]
        for j, actual in enumerate(hypothesis, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def text_scores(reference: str, prediction: str) -> dict:
    expected, observed = normalize(reference), normalize(prediction)
    words = expected.split()
    char_errors = edit_distance(expected, observed)
    word_errors = edit_distance(words, observed.split())
    return {"char_errors": char_errors, "ref_chars": len(expected),
            "word_errors": word_errors, "ref_words": len(words),
            "cer": char_errors / len(expected) if expected else None,
            "wer": word_errors / len(words) if words else None}


class TableHTML(HTMLParser):
    """Lee una cuadrícula HTML sencilla. Las tablas anidadas o con spans quedan pendientes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.current = None
        self.valid = True
        self.table_count = 0
        self.in_table = False
        self.in_row = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table_count += 1
            self.in_table = True
        elif tag == "tr":
            self.valid &= self.in_table and not self.in_row
            self.in_row = True
            self.rows.append([])
        elif tag in {"td", "th"}:
            self.valid &= self.in_row and self.current is None
            self.valid &= all(value == "1" for name, value in attrs if name in {"colspan", "rowspan"})
            self.current = []
        elif tag == "br" and self.current is not None:
            self.current.append(" ")

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)
        elif data.strip():
            self.valid = False

    def handle_endtag(self, tag):
        if tag in {"td", "th"}:
            if self.current is None or not self.rows:
                self.valid = False
            else:
                self.rows[-1].append(normalize("".join(self.current)))
            self.current = None
        elif tag == "tr":
            self.valid &= self.in_row and self.current is None
            self.in_row = False
        elif tag == "table":
            self.valid &= self.in_table and not self.in_row
            self.in_table = False


def table_scores(region: Region, result: Extraction):
    expected = {(cell.row, cell.column): cell for cell in region.cells}
    native = [block for block in result.blocks if block.label == "table"]
    unassigned = 0
    shape_ok = None
    if native:
        shape = set(expected)
        height, width = max(row for row, _ in expected), max(column for _, column in expected)
        if len(native) != 1 or len(shape) != height * width:
            return {"score_note": "La cuadrícula nativa requiere una tabla y una referencia rectangular completa"}
        parsed = TableHTML()
        parsed.feed(native[0].text)
        parsed.close()
        if not parsed.valid or parsed.table_count != 1 or not parsed.rows or parsed.in_table:
            return {"score_note": "La cuadrícula nativa no se pudo interpretar sin ambigüedad"}
        observed = {(i, j): value for i, row in enumerate(parsed.rows, 1)
                    for j, value in enumerate(row, 1)}
        shape_ok = set(observed) == shape
        unassigned = len(result.blocks) - 1 + len(set(observed) - shape)
        method = "cuadricula_nativa"
    else:
        assigned = {key: [] for key in expected}
        for block in result.blocks:
            if not block.text.strip():
                continue
            hits = [key for key, cell in expected.items() if overlaps(block.bbox, cell.bbox)
                    and fraction_inside(pymupdf.Rect(block.bbox), pymupdf.Rect(cell.bbox)) >= 0.75]
            if len(hits) == 1:
                assigned[hits[0]].append(block)
            else:
                unassigned += 1
        observed = {key: Extraction(tuple(items)).text for key, items in assigned.items()}
        method = "proyeccion_roi"
    cells = []
    for (row, column), cell in expected.items():
        value = observed.get((row, column), "")
        cells.append({"row": row, "column": column,
                      "exact": (row, column) in observed and normalize(cell.text) == normalize(value),
                      **text_scores(cell.text, value)})
    return {"cells": cells, "cells_exact": sum(cell["exact"] for cell in cells),
            "cells_total": len(cells), "unassigned_blocks": unassigned,
            "table_method": method, "table_shape_exact": shape_ok}


def score(region: Region | None, result: Extraction) -> dict:
    if region is None or region.status != "validada":
        return {}
    if region.kind == "casilla":
        decided = result.checkbox in {"marcada", "sin_marcar"}
        return {"checkbox_decided": decided, "checkbox_correct": decided and
                region.checkbox == result.checkbox}
    if region.kind == "tabla":
        return table_scores(region, result)
    return text_scores(region.text, result.text)


def combined_scores(rows) -> tuple[float | None, float | None]:
    chars = sum(row["ref_chars"] for row in rows)
    words = sum(row["ref_words"] for row in rows)
    return (sum(row["char_errors"] for row in rows) / chars if chars else None,
            sum(row["word_errors"] for row in rows) / words if words else None)


def project_regions(regions, result: Extraction) -> dict[str, dict]:
    text_regions = [region for region in regions
                    if region.status == "validada" and region.kind not in {"tabla", "casilla"}]
    if not text_regions:
        return {}
    assigned = {region.key: [] for region in text_regions}
    partial = {region.key: 0 for region in text_regions}
    rects = {region.key: pymupdf.Rect(region.bbox) for region in text_regions}
    for block in result.blocks:
        if not block.text.strip():
            continue
        overlapping = [region.key for region in text_regions if overlaps(block.bbox, region.bbox)]
        if not overlapping:
            continue
        contained = [key for key in overlapping
                     if fraction_inside(pymupdf.Rect(block.bbox), rects[key]) >= 0.75]
        if len(contained) == 1 and len(overlapping) == 1:
            assigned[contained[0]].append(block)
        else:
            for key in overlapping:
                partial[key] += 1
    projected = {}
    for region in text_regions:
        scores = text_scores(region.text, Extraction(tuple(assigned[region.key])).text)
        projected[region.key] = {
            "region": region.label,
            "kind": region.kind,
            "page_cer": scores["cer"],
            "page_wer": scores["wer"],
            "page_char_errors": scores["char_errors"],
            "page_word_errors": scores["word_errors"],
            "page_ref_chars": scores["ref_chars"],
            "page_ref_words": scores["ref_words"],
            "page_matched_blocks": len(assigned[region.key]),
            "page_partial_blocks": partial[region.key],
        }
    return projected
