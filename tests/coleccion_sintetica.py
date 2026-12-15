"""Entrada y respuesta sintéticas compartidas por demo y pruebas."""

import json
from pathlib import Path

from src.cu04.ollama import ErrorOllama
from tests.test_cu04_upload import pdf_sintetico

CASE = json.loads((Path(__file__).parent / "fixtures/coleccion.json").read_text(encoding="utf-8"))
PDF_TEXT = CASE["pdfText"]
NOTE = CASE["note"]
DATE = CASE["date"]
FILENAME = CASE["filename"]
FIELD = CASE["fieldId"]


def responder(payload):
    request = json.loads(payload["messages"][1]["content"])
    try:
        if request["variable"]["id"] != FIELD:
            raise ValueError
        pages = request["paginas"]
        if not isinstance(pages, list):
            raise ValueError
        blocks = []
        for page in pages:
            if not isinstance(page, dict) or set(page) != {"bloques"} or not isinstance(page["bloques"], list):
                raise ValueError
            blocks.extend(page["bloques"])
        if len(blocks) != 2 or any(not isinstance(block, list) or len(block) != 2 for block in blocks):
            raise ValueError
        pdf_blocks = [(alias, text) for alias, text in blocks if isinstance(text, str) and text.strip() == PDF_TEXT]
        note_blocks = [(alias, text) for alias, text in blocks if isinstance(text, str) and text == NOTE]
        if len(pdf_blocks) != 1 or len(note_blocks) != 1:
            raise ValueError
        (pdf_alias, _), = pdf_blocks
        (note_alias, _), = note_blocks
        if not all(isinstance(alias, str) for alias, _ in blocks) or pdf_alias == note_alias:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ErrorOllama("ollama_response_invalid") from None
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
        "propuestas": [{"valor": DATE, "bloques": [pdf_alias, note_alias]}],
    })}}


def pdf_fixture():
    return pdf_sintetico(PDF_TEXT)
