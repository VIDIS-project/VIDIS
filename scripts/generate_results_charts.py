#!/usr/bin/env python3
"""Render simple SVG comparisons from authorized historical aggregate metrics."""

from pathlib import Path
from xml.sax.saxutils import escape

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
            f'<text x="{left-18}" y="{y+23}" text-anchor="end" class="label">{escape(label)}</text>'
            f'<rect x="{left}" y="{y}" width="{bar_width:.1f}" height="{bar_h}" rx="9" class="bar bar{i}"/>'
            f'<text x="{left+bar_width+14:.1f}" y="{y+24}" class="value">{value:.2f}{unit}</text>'
        )
    ticks = []
    for i in range(5):
        value = maximum * i / 4
        x = left + value * scale
        ticks.append(f'<line x1="{x:.1f}" y1="88" x2="{x:.1f}" y2="264" class="grid"/>')
        ticks.append(f'<text x="{x:.1f}" y="283" text-anchor="middle" class="tick">{value:g}{unit}</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
<title id="title">{escape(title)}</title><desc id="desc">{escape(subtitle)} {escape(footnote)}</desc>
<style>text{{font-family:Inter,Arial,sans-serif}}.bg{{fill:#f7f9fc}}.title{{font-size:23px;font-weight:700;fill:#162238}}.subtitle{{font-size:14px;fill:#53627a}}.label{{font-size:16px;font-weight:600;fill:#23324a}}.value{{font-size:16px;font-weight:700;fill:#15243b}}.tick,.note{{font-size:12px;fill:#65748b}}.grid{{stroke:#dbe2ec;stroke-width:1}}.bar{{fill:#4577c5}}.bar1{{fill:#26a69a}}.rule{{stroke:#dbe2ec}}</style>
<rect class="bg" width="100%" height="100%" rx="18"/><text x="40" y="42" class="title">{escape(title)}</text><text x="40" y="67" class="subtitle">{escape(subtitle)}</text>
{''.join(ticks)}{''.join(rows)}<line x1="40" y1="300" x2="960" y2="300" class="rule"/><text x="40" y="321" class="note">{escape(footnote)}</text></svg>'''
    (OUT / filename).write_text(svg, encoding="utf-8")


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
