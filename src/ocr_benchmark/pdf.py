"""Apertura, coordenadas relativas, render y lectura de la capa digital."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass

import pymupdf

from .config import BBox, FULL_PAGE, REVIEW_STATUS, overlaps


class EngineError(Exception):
    """Incidencia con un motivo fijo apto para el informe."""

    def __init__(self, reason: str, *, fatal: bool = False):
        super().__init__(reason)
        self.fatal = fatal


@dataclass(frozen=True)
class Block:
    text: str
    bbox: BBox
    source: str
    line: str | None = None
    label: str | None = None
    localized: bool = True


@dataclass(frozen=True)
class Extraction:
    blocks: tuple[Block, ...] = ()
    warnings: tuple[str, ...] = ()
    checkbox: str | None = None
    route: str | None = None

    @property
    def text(self) -> str:
        parts = []
        previous = None
        for block in self.blocks:
            separator = " " if block.line is not None and block.line == previous else "\n"
            parts.extend((separator, block.text))
            previous = block.line
        return "".join(parts).lstrip("\n")


def open_pdf(path):
    try:
        document = pymupdf.open(path)
    except pymupdf.EmptyFileError:
        raise EngineError("PDF vacío") from None
    except (pymupdf.FileNotFoundError, FileNotFoundError):
        raise EngineError("PDF ausente") from None
    except (OSError, RuntimeError, ValueError):
        raise EngineError("PDF dañado o no accesible") from None
    if not document.is_pdf or document.needs_pass or not document.page_count:
        document.close()
        raise EngineError("PDF incompatible, protegido o sin páginas")
    return document


def absolute(page, box: BBox) -> pymupdf.Rect:
    return pymupdf.Rect(box[0] * page.rect.width, box[1] * page.rect.height,
                        box[2] * page.rect.width, box[3] * page.rect.height)


def relative(page, rect) -> BBox:
    visible = pymupdf.Rect(rect) * page.rotation_matrix
    width, height = page.rect.width, page.rect.height
    return tuple(max(0.0, min(1.0, value / size))
                 for value, size in zip(visible, (width, height, width, height)))


@dataclass
class Raster:
    pixmap: pymupdf.Pixmap
    scale: float
    page_width: float
    page_height: float

    def page_bbox(self, coords) -> BBox:
        return tuple(max(0.0, min(1.0, (value + origin) / (self.scale * size)))
                     for value, origin, size in zip(
                         coords, (self.pixmap.x, self.pixmap.y) * 2,
                         (self.page_width, self.page_height) * 2))

    def contains_bbox(self, coords: BBox) -> bool:
        x0, y0, x1, y1 = coords
        return 0 <= x0 < x1 <= self.pixmap.width and 0 <= y0 < y1 <= self.pixmap.height

    def png(self) -> bytes:
        return self.pixmap.tobytes("png")


def render(page, box: BBox, dpi: int, exclusions: tuple[BBox, ...] = ()) -> Raster:
    clip = absolute(page, box)
    scale = dpi / 72
    if clip.width * clip.height * scale ** 2 > 32_000_000:
        raise EngineError("Recorte superior al límite de 32 megapíxeles")
    try:
        pixmap = page.get_pixmap(dpi=dpi, clip=clip, colorspace=pymupdf.csRGB, alpha=False, annots=False)
    except (ValueError, RuntimeError):
        raise EngineError("No se pudo rasterizar la página para OCR") from None
    for excluded in exclusions:
        if overlaps(box, excluded):
            pixel_rect = (absolute(page, excluded) * pymupdf.Matrix(scale, scale)).irect
            pixmap.set_rect(pixel_rect & pixmap.irect, (255, 255, 255))
    return Raster(pixmap, scale, page.rect.width, page.rect.height)


def fraction_inside(subject, container) -> float:
    area = subject.get_area()
    return (subject & container).get_area() / area if area else 0.0


def digital(page, box: BBox, exclusions: tuple[BBox, ...]) -> Extraction:
    clip = absolute(page, box) * page.derotation_matrix
    words = page.get_text("words", clip=clip, sort=True)
    traces = page.get_texttrace() if words else ()
    hidden = [shape for shape in page.get_drawings()
              if shape.get("fill_opacity") == 1 and "f" in shape["type"]
              and len(shape["items"]) == 1 and shape["items"][0][0] == "re"] if words else []
    glyphs = []
    for span in traces:
        for _, _, _, glyph_bbox in span["chars"]:
            glyph = pymupdf.Rect(glyph_bbox)
            if glyph.intersects(clip):
                covered = any(shape["seqno"] > span["seqno"]
                              and fraction_inside(glyph, shape["rect"]) > 0.25
                              for shape in hidden)
                glyphs.append(((glyph.y0 + glyph.y1) / 2, (glyph.x0 + glyph.x1) / 2,
                               covered or span["type"] == 3 or span["opacity"] == 0))
    glyphs.sort()
    blocks = []
    withheld = False
    for x0, y0, x1, y1, word, block, line, _ in words:
        rect = pymupdf.Rect(x0, y0, x1, y1)
        coords = relative(page, rect)
        if any(overlaps(coords, item) for item in exclusions):
            continue
        start = bisect_left(glyphs, (rect.y0,))
        stop = bisect_right(glyphs, (rect.y1, float("inf")))
        hits = [hidden_glyph for _, x, hidden_glyph in glyphs[start:stop] if rect.x0 <= x <= rect.x1]
        if not hits or any(hits):
            withheld = True
            continue
        blocks.append(Block(word, coords, "pymupdf", f"{block}.{line}"))
    if page.rotation:
        blocks.sort(key=lambda block: (round(block.bbox[1], 3), block.bbox[0]))
    warnings = ("Capa invisible u ocultación geométrica detectada",) if withheld else ()
    return Extraction(tuple(blocks), warnings, route="digital")


def image_regions(page, box: BBox) -> list[BBox]:
    candidates = []
    for image in page.get_image_info():
        image_box = relative(page, image["bbox"])
        if overlaps(box, image_box):
            candidates.append((max(box[0], image_box[0]), max(box[1], image_box[1]),
                               min(box[2], image_box[2]), min(box[3], image_box[3])))
    candidates = list(dict.fromkeys(candidates))
    return [candidate for candidate in candidates
            if not any(candidate != other and
                       fraction_inside(pymupdf.Rect(candidate), pymupdf.Rect(other)) > 0.99
                       for other in candidates
                       if pymupdf.Rect(other).get_area() > pymupdf.Rect(candidate).get_area())]


def warmup_pdf():
    document = pymupdf.open()
    page = document.new_page(width=180, height=75)
    page.insert_text((12, 38), "OCR 0123", fontsize=16)
    return document


def draw_grid(page, regions, step: int, destination):
    with pymupdf.open() as preview:
        target = preview.new_page(width=page.rect.width, height=page.rect.height)
        target.insert_image(target.rect, stream=render(page, FULL_PAGE, 144).png())
        color = (0, 0.35, 0.75)
        for percent in range(step, 100, step):
            coordinate = percent / 100
            x = target.rect.width * coordinate
            y = target.rect.height * coordinate
            target.draw_line((x, 0), (x, target.rect.height), color=color, width=0.4)
            target.draw_line((0, y), (target.rect.width, y), color=color, width=0.4)
            target.insert_text((x + 1, 10), f"{coordinate:.2f}", fontsize=7, color=color)
            target.insert_text((2, y - 2), f"{coordinate:.2f}", fontsize=7, color=color)
        for region in regions:
            rect = absolute(target, region.bbox)
            outline = ((0.8, 0.1, 0.05) if region.status == "excluida"
                       else (0.7, 0.42, 0.0) if region.status == REVIEW_STATUS else (0.05, 0.5, 0.15))
            target.draw_rect(rect, color=outline, width=1)
            target.insert_text((rect.x0 + 2, max(8, rect.y0 - 2)), region.key,
                               fontsize=8, color=outline)
            for cell in region.cells:
                target.draw_rect(absolute(target, cell.bbox), color=outline, width=0.5)
        preview.save(destination)
