"""Genera PDF y referencias sintéticas sin depender de fuentes instaladas."""

import argparse
import json
from pathlib import Path

import pymupdf

from src.ocr_benchmark.config import WORK, local_path

WIDTH, HEIGHT = 420, 320


def line(page, value, x, y, fontsize=17):
    page.insert_font(fontname="fixture", fontbuffer=pymupdf.Font("helv").buffer)
    page.insert_text((x, y), value, fontsize=fontsize, fontname="fixture")


def raster(page, destination, clip=None):
    pix = page.get_pixmap(dpi=240, clip=clip)
    destination.insert_image(clip or destination.rect, stream=pix.tobytes("png"))


def coords(box):
    return [box[0] / WIDTH, box[1] / HEIGHT, box[2] / WIDTH, box[3] / HEIGHT]


def create_fixtures(directory: Path):
    directory.mkdir(parents=True, exist_ok=False)
    annotations = []

    def roi(doc, key, kind, box, status="validada", **reference):
        annotations.append({"document": doc, "page": 1, "id": key, "kind": kind,
                            "bbox": coords(box), "status": status, **reference})

    def new(pdf):
        return pdf.new_page(width=WIDTH, height=HEIGHT)

    with pymupdf.open() as pdf:
        page = new(pdf)
        line(page, "Índice sintético: 042", 36, 58)
        line(page, "Texte synthétique : été, garçon, cœur.", 36, 94)
        line(page, "MARCADOR CUBIERTO", 36, 182)
        page.draw_rect(pymupdf.Rect(30, 163, 249, 186), fill=(0, 0, 0), width=0)
        pdf.save(directory / "digital.pdf")
    roi("digital", "caracteres", "digital", (24, 32, 385, 110),
        text="Índice sintético: 042\nTexte synthétique : été, garçon, cœur.")
    roi("digital", "cubierta", "texto", (29, 162, 250, 187), "excluida", reason="tapada")

    with pymupdf.open() as drawing, pymupdf.open() as pdf:
        source = new(drawing)
        line(source, "Inventario de materiales", 36, 80, 20)
        line(source, "Catorce cuadernos azules.", 36, 124)
        line(source, "Cinco carpetas y un lápiz.", 36, 155)
        raster(source, new(pdf))
        pdf.save(directory / "escaneo.pdf")
    roi("escaneo", "impreso", "impreso", (25, 50, 390, 172),
        text="Inventario de materiales\nCatorce cuadernos azules.\nCinco carpetas y un lápiz.")

    with pymupdf.open() as drawing, pymupdf.open() as pdf:
        source = new(drawing)
        line(source, "Formulario de biblioteca", 39, 56)
        for x, label in [(41, "Préstamo"), (213, "Devolución")]:
            source.draw_rect((x, 90, x + 21, 111), color=(0, 0, 0), width=1.5)
            line(source, label, x + 30, 107)
        source.draw_polyline([(44, 100), (50, 106), (59, 94)], color=(0, 0, 0), width=3.5)
        for points in [[(44, 205), (42, 232)], [(62, 206), (63, 231)],
                       [(44, 218), (63, 219)], [(74, 207), (75, 231)]]:
            source.draw_polyline(points, color=(0, 0, 0), width=2.2)
        raster(source, new(pdf))
        pdf.save(directory / "formulario.pdf")
    roi("formulario", "rotulo", "formulario", (28, 32, 310, 65), text="Formulario de biblioteca")
    roi("formulario", "prestamo", "casilla", (39, 88, 64, 113), state="marcada")
    roi("formulario", "devolucion", "casilla", (211, 88, 236, 113), state="sin_marcar")
    roi("formulario", "trazo", "manuscrito", (30, 189, 100, 245), text="HI")

    with pymupdf.open() as drawing, pymupdf.open() as pdf:
        source = new(drawing)
        values = [("Material", "Cantidad"), ("Papel", "15"), ("Cartón", "27")]
        cells = []
        for row, values_row in enumerate(values, 1):
            for column, value in enumerate(values_row, 1):
                x = 50 + (column - 1) * 138
                y = 68 + (row - 1) * 35
                line(source, value, x + 9, y + 24)
                cells.append({"row": row, "column": column, "bbox": coords((x, y, x + 138, y + 35)),
                              "text": value})
        source.draw_polyline([(80, 270), (123, 229), (200, 255), (250, 225)], color=(0, 0, 0), width=2)
        raster(source, new(pdf))
        pdf.save(directory / "tabla.pdf")
    roi("tabla", "inventario", "tabla", (44, 61, 332, 176), cells=cells)
    roi("tabla", "grafico", "texto", (70, 219, 260, 278), "excluida", reason="grafico")

    with pymupdf.open() as drawing, pymupdf.open() as pdf:
        source, page = new(drawing), new(pdf)
        line(source, "SELLO COMÚN", 34, 119)
        line(source, "ANEXO ESCANEADO 007", 34, 169)
        raster(source, page, pymupdf.Rect(28, 94, 300, 182))
        line(page, "CABECERA DIGITAL", 34, 56)
        line(page, "SELLO COMÚN", 34, 119)
        pdf.save(directory / "mixto.pdf")
    roi("mixto", "todo", "mixto", (24, 32, 332, 192),
        text="CABECERA DIGITAL\nSELLO COMÚN\nANEXO ESCANEADO 007")

    (directory / "anotaciones.json").write_text(
        json.dumps({"version": 1, "regions": annotations}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=WORK / "fixtures_sinteticas")
    create_fixtures(local_path(parser.parse_args().out))
