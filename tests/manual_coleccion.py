"""Demostración local de colección con una fixture y transporte sintéticos."""
import argparse
from pathlib import Path
from shlex import quote
from tempfile import TemporaryDirectory

import uvicorn

from src.cu04.web import create_app
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.coleccion_sintetica import DATE, FIELD, FILENAME, NOTE, pdf_fixture, responder
from tests.test_cu04_ollama import OllamaDoble


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, choices=(5173, 8000), default=5173)
    args = parser.parse_args()
    transport = OllamaDoble()
    transport.respuesta = responder
    with TemporaryDirectory(prefix="cu04-coleccion-demo-") as directory:
        root = Path(directory)
        pdf = root / FILENAME
        pdf.write_bytes(pdf_fixture())
        note = root / "nota-sintetica.txt"
        note.write_bytes(NOTE.encode("utf-8"))
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel=transport.modelos[0]),
            redcap=RedcapPreferences(),
        ))
        app = create_app(temp_root=root / "runs", settings_root=root / "settings",
                         ollama_transport=transport, collection_demo=True)
        print(f"Demostración sintética http://127.0.0.1:{args.port}\n"
              f"Fuentes disponibles en cualquier orden. PDF sintético: {pdf}\n"
              f"Nota exacta: {note}\n"
              f"En otra terminal, copia la nota con: xclip -selection clipboard -i < {quote(str(note))}\n"
              f"Para probar ambos recorridos, añade el texto y el PDF en órdenes alternos.\n"
              f"Pega en «Texto pegado» y pulsa «Añadir texto». Debe contar {len(NOTE)} caracteres.\n"
              f"Vista previa de la nota: {NOTE!r}\nVariable única: fila 367 ({FIELD})\n"
              f"Resultado esperado: sugerencia {DATE} con contexto D1 y T1. "
              "Cobertura no acreditada, texto sin resaltado y confirmación humana explícita.", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
