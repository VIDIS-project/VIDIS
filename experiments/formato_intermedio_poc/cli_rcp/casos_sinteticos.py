from copy import deepcopy


BLOQUES = {
    "D1": {
        1: {"B1": "El 3 de marzo de 2026 se descarta afección Alfa."},
        2: {"B1": "Diagnóstico confirmado de afección Alfa. Fecha indicada en D2."},
    },
    "D2": {
        1: {"B1": "En 2024, marcador Gamma: 5 unidades."},
        4: {"B2": "Fecha del diagnóstico de afección Alfa: 6 de julio de 2020."},
    },
    "D3": {
        1: {"B1": "El 3 de marzo de 2026 se confirma afección Alfa."},
        2: {"B1": "En 2025, marcador Gamma: 8 unidades."},
    },
    "D4": {1: {"B1": "En 2024, marcador Gamma: 5 unidades."}, 2: {}},
    "D5": {1: {"B1": "Sospecha de afección Alfa; pendiente de estudio."}},
    "D6": {1: {"B1": "Marcador Gamma: 5 unidades."}},
    "D7": {1: {"B1": "Antecedentes familiares: la madre presenta afección Alfa."}},
}
INCIDENCIA = {
    "motivo": "Fallo sintético de lectura",
    "efecto": "Página sin contenido evaluable",
    "referencia": {"documento_id": "D4", "pagina": 2},
}


def entrada_documental():
    documentos = []
    for documento_id, paginas in BLOQUES.items():
        paginas_doc = []
        for numero in range(1, max(paginas) + 1):
            bloques = paginas.get(numero, {})
            estado = "contenido_disponible" if bloques else "sin_texto_recuperado"
            if (documento_id, numero) == ("D4", 2):
                estado = "error_de_procesamiento"
            paginas_doc.append({
                "numero": numero,
                "naturaleza": "digital" if bloques else "no_determinada",
                "estado": estado,
                "elementos": [
                    {"id": id_bloque, "clase": "texto", "contenido": texto}
                    for id_bloque, texto in bloques.items()
                ],
            })
        documentos.append({
            "id": documento_id,
            "nombre_archivo": f"{documento_id}.pdf",
            "estado_validacion": "admitido",
            "numero_paginas": len(paginas_doc),
            "paginas": paginas_doc,
        })
    return {
        "id": "E1",
        "estado_global": "procesado_con_incidencias",
        "documentos": documentos,
        "incidencias": [deepcopy(INCIDENCIA)],
    }


def fecha(expresion, precision):
    return {"expresion": expresion, "precision": precision}


def evidencia(documento_id, pagina, elemento_id, *aporta, fecha_documento=None, fragmento=None):
    return {
        "referencia": {"documento_id": documento_id, "pagina": pagina, "elemento_id": elemento_id},
        "fragmento": BLOQUES[documento_id][pagina][elemento_id] if fragmento is None else fragmento,
        "aporta": list(aporta) if aporta else ["mencion"],
        "fecha_documento": fecha_documento,
    }


def mencion(id_mencion, evidencias, *, polaridad="afirmada", rol="candidato", **detalle):
    return {
        "id": id_mencion,
        "rol": rol,
        "polaridad": polaridad,
        "sujeto": "paciente",
        "evidencias": evidencias,
        **detalle,
    }


def resultado(*menciones, variable="alfa", estado="respaldado", documentos=("D1",), **detalle):
    return {
        "id": "C1",
        "variable_id": variable,
        "definicion_ref": f"seleccion-sintetica/{variable}",
        "cobertura": {"documentos_evaluados": list(documentos), "desenlace_busqueda": "terminada"},
        "estado": estado,
        "menciones": list(menciones),
        **detalle,
    }


def salida(*resultados):
    return {"entrada_documental_id": "E1", "resultados": list(resultados)}
