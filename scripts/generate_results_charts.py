#!/usr/bin/env python3
"""Render editable SVGs and high-resolution PNGs from authorized aggregates."""

from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets"


def chart(filename: str, title: str, subtitle: str, labels: list[str], values: list[float],
          maximum: float, unit: str, footnote: str) -> None:
    width, height = 1000, 330
    left, right, top, row_gap, bar_h = 300, 920, 105, 78, 34
    scale = (right - left) / maximum
    rows = []
    for i, (label, value) in enumerate(zip(labels, values)):
        y = top + i * row_gap
        bar_width = value * scale
        rows.append(
            f'<text x="{left-18}" y="{y+23}" text-anchor="end" font-family="Arial,sans-serif" '
            f'font-size="16" font-weight="600" fill="#23324a">{escape(label)}</text>'
            f'<rect x="{left}" y="{y}" width="{bar_width:.1f}" height="{bar_h}" rx="9" '
            f'fill="{"#4577c5" if i == 0 else "#26a69a"}"/>'
            f'<text x="{left+bar_width+14:.1f}" y="{y+24}" font-family="Arial,sans-serif" '
            f'font-size="16" font-weight="700" fill="#15243b">{value:.2f}{unit}</text>'
        )
    ticks = []
    for i in range(5):
        value = maximum * i / 4
        x = left + value * scale
        ticks.append(f'<line x1="{x:.1f}" y1="88" x2="{x:.1f}" y2="264" stroke="#dbe2ec" stroke-width="1"/>')
        ticks.append(f'<text x="{x:.1f}" y="283" text-anchor="middle" font-family="Arial,sans-serif" '
                     f'font-size="12" fill="#65748b">{value:g}{unit}</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
<title id="title">{escape(title)}</title><desc id="desc">{escape(subtitle)} {escape(footnote)}</desc>
<rect width="100%" height="100%" rx="18" fill="#f7f9fc"/>
<text x="40" y="42" font-family="Arial,sans-serif" font-size="23" font-weight="700" fill="#162238">{escape(title)}</text>
<text x="40" y="67" font-family="Arial,sans-serif" font-size="14" fill="#53627a">{escape(subtitle)}</text>
{''.join(ticks)}{''.join(rows)}
<line x1="40" y1="300" x2="960" y2="300" stroke="#dbe2ec"/>
<text x="40" y="321" font-family="Arial,sans-serif" font-size="12" fill="#65748b">{escape(footnote)}</text></svg>'''
    svg_path = OUT / filename
    svg_path.write_text(svg, encoding="utf-8")
    # Rasterize the same vector source at 3x (3000 px wide) to avoid differences
    # between GitHub's SVG renderer and browser/font implementations.
    with pymupdf.open(stream=svg.encode("utf-8"), filetype="svg") as document:
        pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(3, 3), alpha=False)
        pixmap.save(svg_path.with_suffix(".png"))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    chart("ocr-cer-comparison.svg", "OCR character error rate", "Historical OCR baseline · lower is better",
          ["Tesseract", "PP-OCRv6 small"], [16.12, 7.00], 20, "%",
          "11 pages · 1 patient · 41 text crops; small exploratory sample, not broad validation.")
    chart("model-f1-comparison.svg", "Clinical extraction F1", "Historical comparison · same document sample",
          ["OCR + LLM", "VLM"], [67.9, 63.5], 100, "%",
          "11 documents · 3 fields · incomplete references; exploratory, not clinical validation.")


if __name__ == "__main__":
    main()
