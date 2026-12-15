"""Propuestas de un doble para fuentes ficticias. Cada cita viene del PDF de ensayo."""

import json
from dataclasses import dataclass

TRATAMIENTO = "tipo_de_tratamiento1"
TOTAL = "lineas_de_quimioterapia_re"
TOTAL_CLINICO = "total_lineas_ensayo_103"


@dataclass(frozen=True)
class Muestra:
    campo: str
    cita: str
    valor: str | int
    polaridad: str = "afirmada"
    sujeto: str = "paciente"
    rol: str = "candidato"


SEGUNDA = (
    Muestra("linea_qt_2", "Segunda línea de quimioterapia: esquema Beta.", "Beta"),
    Muestra("ciclos_qt_2", "Segunda línea: recibió 4 ciclos de quimioterapia.", "4"),
    Muestra("inicio_qt_linea_2", "Segunda línea: inició quimioterapia el 15/03/2024.", "15/03/2024"),
    Muestra("fecha_progresion_linea_2", "Progresión de segunda línea el 10/08/2024.", "10/08/2024"),
    Muestra("fecha_ultimo_seguimiento_l_2", "Último seguimiento de segunda línea el 12/09/2024.", "12/09/2024"),
)
TERCERA = (
    Muestra("linea_qt_3", "Tercera línea de quimioterapia: esquema Gamma.", "Gamma"),
    Muestra("ciclos_qt_3", "Tercera línea: recibió 2 ciclos de quimioterapia.", "2"),
    Muestra("inicio_qt_linea_3", "Tercera línea: inició quimioterapia el 18/12/2024.", "18/12/2024"),
    Muestra("fecha_progresion_linea_3", "Progresión de tercera línea el 20/01/2025.", "20/01/2025"),
    Muestra("fecha_ultimo_seguimiento_l_3", "Último seguimiento de tercera línea el 03/02/2025.", "03/02/2025"),
)

QUIMIOTERAPIA = Muestra(TRATAMIENTO, "Recibió quimioterapia.", "Quimioterapia")
QUIMIOTERAPIA_NEGADA = Muestra(TRATAMIENTO, "No recibió quimioterapia.", "Quimioterapia", polaridad="negada")
CIRUGIA = Muestra(TRATAMIENTO, "Recibió cirugía.", "Cirugía")


def total(numero):
    return Muestra(TOTAL_CLINICO, f"Total de líneas de quimioterapia recibidas: {numero}.", numero)


def respuesta(payload, muestras, *, contextual=None, contradiccion=False, truncada=False, cita_inventada=False):
    solicitud = json.loads(payload["messages"][1]["content"])
    variable = solicitud["variable"]["id"]
    bloques = solicitud["bloques"]
    menciones = []
    for muestra in muestras:
        if muestra.campo != variable:
            continue
        bloque = next(bloque for bloque in bloques if muestra.cita in bloque["texto"])
        menciones.append({
            "id": f"M{len(menciones) + 1}", "rol": muestra.rol, "sujeto": muestra.sujeto,
            "polaridad": muestra.polaridad, "valor": muestra.valor,
            "evidencias": [{
                "referencia": bloque["referencia"],
                "fragmento": "Cita que no figura en el PDF" if cita_inventada else muestra.cita,
                "aporta": ["mencion"],
            }],
        })
    contenido = {
        "variable_id": variable, "desenlace_busqueda": "truncada" if truncada else "terminada",
        "bloques_evaluados": [bloque["referencia"] for bloque in bloques],
        "menciones": menciones,
    }
    if menciones and contextual:
        contenido["motivo_contextual"] = contextual
    if contradiccion and len(menciones) == 2:
        contenido["relaciones"] = [{"primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion"}]
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}
