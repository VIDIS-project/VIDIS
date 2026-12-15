"""Perfil local de #100. El orquestador y el adaptador LLM son los de producción."""

import argparse
import json
from dataclasses import replace
from pathlib import Path

import uvicorn

from src.cu04.config import load_config
from src.cu04.csv_export import SyntheticFormat
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests import redcap_synthetic_server as redcap
from tests.test_cu04_ollama import OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

LOTES = Path(__file__).parent / "fixtures" / "lotes_100"
MUESTRA = (
    ("codigo", "Código de muestra: A-007", "A-007"),
    ("cantidad", "Cantidad de muestra: 3", 3),
    ("fecha", "Fecha de toma: 12/05/2024", "12/05/2024"),
    ("tipo", "Tipo de muestra: Alfa", "Alfa"),
)

VISIBILIDAD = (
    ("lineas_ensayo", "Total sintético de líneas: 3", 3),
    ("inicio_ensayo", "Inicio sintético: 12/05/2024", "12/05/2024"),
)


def muestra_pdf():
    return pdf_sintetico("\n".join(linea for _, linea, _ in MUESTRA))


TRATAMIENTOS = (
    ("Recibió quimioterapia.", "Quimioterapia", "afirmada"),
    ("No recibió quimioterapia.", "Quimioterapia", "negada"),
    ("Recibió cirugía.", "Cirugía", "afirmada"),
)


def visibilidad_pdf(cita):
    return pdf_sintetico("\n".join([cita, *(linea for _, linea, _ in VISIBILIDAD)]))


def respuesta_muestra(payload):
    solicitud = json.loads(payload["messages"][1]["content"])
    variable = solicitud["variable"]
    menciones = []
    for field, literal, value in (*MUESTRA, *VISIBILIDAD):
        if variable["id"] != f"clin_{field}":
            continue
        if not variable["criterios"]["clinical_scope"].startswith("Recuperar "):
            raise ValueError("Falta el ámbito clínico configurado")
        for bloque in solicitud["bloques"]:
            if literal in bloque["texto"]:
                menciones.append({
                    "id": f"M{len(menciones) + 1}", "rol": "candidato", "sujeto": "paciente",
                    "polaridad": "afirmada", "valor": value,
                    "evidencias": [{"referencia": bloque["referencia"], "fragmento": literal, "aporta": ["mencion"]}],
                })
    if variable["id"] == "tipo_de_tratamiento1":
        for literal, value, polaridad in TRATAMIENTOS:
            for bloque in solicitud["bloques"]:
                if literal in bloque["texto"]:
                    menciones.append({
                        "id": f"M{len(menciones) + 1}", "rol": "candidato", "sujeto": "paciente",
                        "polaridad": polaridad, "valor": value,
                        "evidencias": [{"referencia": bloque["referencia"], "fragmento": literal, "aporta": ["mencion"]}],
                    })
    contenido = {
        "variable_id": variable["id"], "desenlace_busqueda": "terminada",
        "bloques_evaluados": [bloque["referencia"] for bloque in solicitud["bloques"]],
        "menciones": menciones,
    }
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}


def app_ensayo(root, ollama, transport):
    preferences = PreferenceFile(root / "settings")
    preferences.save(Preferences(inference=InferencePreferences(mode="local", localModel="clinico:8b"),
                                 redcap=RedcapPreferences()))
    dictionary = load_config(LOTES, piloto=json.loads(load_fixtures()[CONFIG]))["dictionary_ref"]
    target = replace(redcap.config(transport, enable_creation=True), dictionary_ref=dictionary)
    csv = SyntheticFormat("ficticio", ("actualizacion", "alta"), (("record", "demo_id"),),
                          tuple((field, field) for field, _, _ in MUESTRA), ())
    return create_app(temp_root=root / "runs", settings_root=root / "settings", ollama_transport=ollama, ollama_asistida=False,
                      upload_lots=LOTES, csv_format=csv, redcap_config=target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    args.profile.mkdir(parents=True, exist_ok=True)
    (args.profile / "muestra.pdf").write_bytes(muestra_pdf())
    for (cita, _, _), nombre in zip(TRATAMIENTOS, ("afirmada", "negada", "indeterminada"), strict=True):
        (args.profile / f"visibilidad-{nombre}.pdf").write_bytes(visibilidad_pdf(cita))
    ollama = OllamaDoble()
    ollama.respuesta = respuesta_muestra
    uvicorn.run(app_ensayo(args.profile, ollama, redcap.RedcapTransport()),
                host="127.0.0.1", port=8000, proxy_headers=False, access_log=False)
