"""Servidor de comprobación manual para una entrada ficticia, sin Ollama ni red externa."""

from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from src.cu04.web import create_app
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.test_cu04_ollama import OllamaDoble
from tests.text_review_124 import FIELDS, TEXT, respond


def main():
    transport = OllamaDoble()
    transport.respuesta = respond
    with TemporaryDirectory(prefix="cu04-texto-sintetico-") as directory:
        root = Path(directory)
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel=transport.modelos[0]),
            redcap=RedcapPreferences(),
        ))
        app = create_app(temp_root=root / "runs", settings_root=root / "settings", ollama_transport=transport, ollama_asistida=False,
                         upload_lots=Path(__file__).resolve().parents[1] / "config/lotes")
        print("Caso sintético #124. En la modalidad de texto, selecciona estos campos:\n"
              + ", ".join(FIELDS) + "\nConfirma paciente único y pega exactamente:\n\n"
              + TEXT + "\n\nEl doble presenta citas familiares y del paciente, una posición inválida y una búsqueda interrumpida.",
              flush=True)
        uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
