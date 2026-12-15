"""Servidor local con doble de inferencia para la regresión de origen en navegador."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from src.cu04.ollama import ErrorOllama
from src.cu04.web import create_app
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.test_cu04_ollama import OllamaDoble

FIELD = "fecha_ultimo_seguimiento_l"
QUOTE = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024"
PASTED = "😀\n" + QUOTE
PASTED_SUGGESTION = "😀e\u0301\n" + QUOTE


def respond(payload):
    data = json.loads(payload["messages"][1]["content"])
    blocks = data["bloques"]
    proposal = {
        "variable_id": data["variable"]["id"], "desenlace_busqueda": "terminada",
        "bloques_evaluados": [block["referencia"] for block in blocks],
    }
    if "CitaPropuestaTexto" in payload["format"]["$defs"]:
        if (data["variable"]["id"] != FIELD or len(blocks) != 1
                or blocks[0]["referencia"] != "1"
                or blocks[0]["texto"] not in (PASTED, PASTED_SUGGESTION)):
            raise ErrorOllama("ollama_response_invalid")
        role = "contextual" if blocks[0]["texto"] == PASTED_SUGGESTION else "candidato"
        proposal["menciones"] = [{
            "id": "M1", "rol": role, "polaridad": "afirmada", "sujeto": "paciente",
            "valor": "12/05/2024", "fecha_hecho": {"expresion": "12/05/2024", "precision": "dia"},
            "evidencias": [{"referencia": {"bloque_id": blocks[0]["referencia"]}, "fragmento": QUOTE,
                            "aporta": ["mencion", "fecha_hecho"]}],
        }]
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(proposal)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, choices=(5173, 8000), default=5173)
    args = parser.parse_args()
    transport = OllamaDoble()
    transport.respuesta = respond
    with TemporaryDirectory(prefix="cu04-browser-test-") as directory:
        root = Path(directory)
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel=transport.modelos[0]),
            redcap=RedcapPreferences(),
        ))
        app = create_app(temp_root=root / "runs", settings_root=root / "settings", ollama_transport=transport, ollama_asistida=False)
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
