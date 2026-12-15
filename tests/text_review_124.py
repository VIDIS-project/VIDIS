"""Doble clínico sintético compartido por la API y demo-texto de #124."""

import json
from pathlib import Path

from src.cu04.ollama import ErrorOllama

CASE = json.loads((Path(__file__).parent / "fixtures/texto_revision_124.json").read_text(encoding="utf-8"))
TEXT = CASE["text"]
FIELDS = CASE["fieldIds"]


def respond(payload):
    try:
        request = json.loads(payload["messages"][1]["content"])
        variable = request["variable"]["id"]
        blocks = request["bloques"]
    except (IndexError, KeyError, TypeError, ValueError):
        raise ErrorOllama("ollama_response_invalid") from None
    if variable not in FIELDS or blocks != [{"referencia": "1", "texto": TEXT}]:
        raise ErrorOllama("ollama_response_invalid")
    block = blocks[0]
    ref = block["referencia"]
    findings = []
    if variable != CASE["partialField"]:
        for item in CASE["mentions"]:
            if item["field"] != variable:
                continue
            start = len(TEXT[:TEXT.index(item["quote"])])
            evidence = {
                "referencia": {"bloque_id": ref, "inicio": start, "fin": start + len(item["quote"])},
                "fragmento": item["quote"], "aporta": ["mencion"],
            }
            mention = {
                "id": item["id"], "rol": item.get("role", "candidato"),
                "polaridad": "afirmada", "sujeto": item.get("subject", "paciente"),
                "valor": item["value"], "evidencias": [evidence],
            }
            if variable in ("inicio_qt_linea_1", "fecha_progresion_linea_1"):
                evidence["aporta"].append("fecha_hecho")
                mention["fecha_hecho"] = {"expresion": item["value"], "precision": "dia"}
            if variable == CASE["badLocationField"]:
                evidence["referencia"]["inicio"] += 1
            findings.append(mention)
    partial = variable == CASE["partialField"]
    result = {
        "variable_id": variable,
        "desenlace_busqueda": "interrumpida" if partial else "terminada",
        "bloques_evaluados": [] if partial else [ref],
        "bloques_parciales": [ref] if partial else [],
        "menciones": findings,
    }
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(result)}}
