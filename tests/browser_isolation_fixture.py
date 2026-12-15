"""Servidor local sintético para verificar aislamiento de pestaña, cierre incierto y respuestas tardías (#123)."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import redcap_synthetic_server as synthetic
from src.cu04.ollama import ErrorOllama
from src.cu04.web import create_app
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.test_cu04_ollama import OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

FIELD = "fecha_ultimo_seguimiento_l"
FILENAME = "mismo.pdf"

PDF_A_TEXT = "Informe A CANARIO-BROWSER-A. Último seguimiento primera línea FOLFOX."
PDF_B_TEXT = "Informe B CANARIO-BROWSER-B. Último seguimiento primera línea FOLFOX."
PDF_STRICT_B_QUOTE = "Último seguimiento de la primera línea de FOLFOX el 03/03/2026"
PDF_STRICT_B_TEXT = f"CANARIO-PDF-STRICT-B. {PDF_STRICT_B_QUOTE}."

NOTE_A = "Nota A CANARIO-BROWSER-A. Fecha de visita: 11/01/2024"
NOTE_B = "Nota B CANARIO-BROWSER-B. Fecha de visita: 22/02/2025"

STRICT_QUOTE_A = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024"
STRICT_TEXT_A = "😀e\u0301\nCANARIO-STRICT-A\n" + STRICT_QUOTE_A


def respond_assisted(payload):
    request = json.loads(payload["messages"][1]["content"])
    if request["variable"]["id"] != FIELD:
        raise ErrorOllama("ollama_response_invalid")
    blocks = [pair for page in request["paginas"] for pair in page["bloques"]]
    aliases = [alias for alias, _ in blocks]
    joined = "\n".join(text for _, text in blocks)
    if "CANARIO-BROWSER-A" in joined:
        value = "11/01/2024"
    elif "CANARIO-BROWSER-B" in joined:
        value = "22/02/2025"
    else:
        raise ErrorOllama("ollama_response_invalid")
    return {
        "done": True, "done_reason": "stop",
        "message": {"content": json.dumps({"propuestas": [{"valor": value, "bloques": aliases[:2]}]})},
    }


def respond_strict(payload):
    request = json.loads(payload["messages"][1]["content"])
    if request["variable"]["id"] != FIELD:
        raise ErrorOllama("ollama_response_invalid")
    blocks = request["bloques"]
    ref = blocks[0]["referencia"]
    text = blocks[0]["texto"]
    if "CitaPropuestaTexto" in payload["format"]["$defs"]:
        if text != STRICT_TEXT_A:
            raise ErrorOllama("ollama_response_invalid")
        proposal = {
            "variable_id": FIELD, "desenlace_busqueda": "terminada",
            "bloques_evaluados": [ref],
            "menciones": [{
                "id": "M1", "rol": "candidato", "polaridad": "afirmada", "sujeto": "paciente",
                "valor": "12/05/2024", "fecha_hecho": {"expresion": "12/05/2024", "precision": "dia"},
                "evidencias": [{"referencia": {"bloque_id": ref}, "fragmento": STRICT_QUOTE_A,
                                "aporta": ["mencion", "fecha_hecho"]}],
            }],
        }
    else:
        if PDF_STRICT_B_QUOTE not in text:
            raise ErrorOllama("ollama_response_invalid")
        proposal = {
            "variable_id": FIELD, "desenlace_busqueda": "terminada",
            "bloques_evaluados": [ref],
            "menciones": [{
                "id": "M1", "rol": "candidato", "polaridad": "afirmada", "sujeto": "paciente",
                "valor": "03/03/2026", "fecha_hecho": {"expresion": "03/03/2026", "precision": "dia"},
                "evidencias": [{"referencia": ref, "fragmento": PDF_STRICT_B_QUOTE,
                                "aporta": ["mencion", "fecha_hecho"]}],
            }],
        }
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(proposal)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("assisted", "strict"), required=True)
    parser.add_argument("--port", type=int, choices=(5173, 8000), default=5173)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()

    doble = OllamaDoble()
    doble.respuesta = respond_assisted if args.mode == "assisted" else respond_strict
    redcap_transport = synthetic.RedcapTransport()
    with TemporaryDirectory(prefix=f"cu04-123-browser-{args.mode}-") as directory:
        root = Path(directory)
        dir_a = root / "a"
        dir_b = root / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        pdf_a = dir_a / FILENAME
        pdf_b = dir_b / FILENAME
        pdf_a.write_bytes(pdf_sintetico(PDF_A_TEXT))
        pdf_b.write_bytes(pdf_sintetico(PDF_B_TEXT if args.mode == "assisted" else PDF_STRICT_B_TEXT))

        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel=doble.modelos[0]),
            redcap=RedcapPreferences(),
        ))
        app = create_app(
            temp_root=root / "runs",
            settings_root=root / "settings",
            ollama_transport=doble,
            ollama_asistida=args.mode == "assisted",
            collection_demo=args.mode == "assisted",
            csv_format=synthetic.csv_format(),
            redcap_config=synthetic.config(redcap_transport, enable_creation=True),
        )
        manifest = {
            "url": f"http://127.0.0.1:{args.port}",
            "pdfA": str(pdf_a),
            "pdfB": str(pdf_b),
            "filename": FILENAME,
            "noteA": NOTE_A,
            "noteB": NOTE_B,
            "strictTextA": STRICT_TEXT_A,
            "strictQuoteA": STRICT_QUOTE_A,
        }
        args.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
