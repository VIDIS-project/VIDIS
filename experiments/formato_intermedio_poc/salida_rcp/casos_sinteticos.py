from copy import deepcopy

from ..cli_rcp.casos_sinteticos import INCIDENCIA, evidencia, fecha, mencion, resultado
from ..cli_rcp.casos_sinteticos import entrada_documental as entrada_documental_cli


DETALLE = "Detalle sintético de Alfa"
GAMMA_FUERA_RANGO = "Marcador Gamma: 125 u."
ALFA_ESTADO_SIN_REGLA_AUSENCIA = {
    "diccionario_ref": "DS-01/variante-sin-regla-de-ausencia",
    "campo_id": "alfa_estado",
    "opciones": [11, 22, 99],
}


def entrada_documental():
    datos = entrada_documental_cli()
    datos["documentos"].append({
        "id": "D8",
        "nombre_archivo": "D8.pdf",
        "estado_validacion": "admitido",
        "numero_paginas": 1,
        "paginas": [{
            "numero": 1,
            "naturaleza": "digital",
            "estado": "contenido_disponible",
            "elementos": [
                {"id": "B1", "clase": "texto", "contenido": DETALLE},
                {"id": "B2", "clase": "texto", "contenido": GAMMA_FUERA_RANGO},
            ],
        }],
    })
    return datos


def alfa_negada():
    return resultado(mencion(
        "M1", [evidencia("D1", 1, "B1")], polaridad="negada", valor="afección Alfa",
    ), estado="negacion_documentada")


def alfa_encontrada():
    return resultado(mencion("M1", [evidencia("D3", 1, "B1")], valor="afección Alfa"), documentos=("D3",))


def alfa_no_encontrada():
    return resultado(estado="no_encontrado", documentos=("D6",), motivo="Sin mención de Alfa en D6")


def alfa_contradictoria():
    return resultado(
        mencion("M1", [evidencia("D3", 1, "B1")], valor="afección Alfa"),
        mencion("M2", [evidencia("D1", 1, "B1")], valor="afección Alfa", polaridad="negada"),
        documentos=("D3", "D1"), estado="contradictorio", ambito_temporal="3 de marzo de 2026",
        relaciones=[{"primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion"}],
    )


def gamma_pendiente():
    return resultado(
        mencion("M1", [evidencia("D2", 1, "B1", "mencion", "fecha_hecho")],
                valor=5, unidad="u", fecha_hecho=fecha("2024", "anio")),
        mencion("M2", [evidencia("D3", 2, "B1", "mencion", "fecha_hecho")],
                valor=8, unidad="u", fecha_hecho=fecha("2025", "anio")),
        id="C2", variable="gamma", documentos=("D2", "D3"), seleccion_temporal_pendiente=True,
    )


def detalle_alfa():
    return resultado(mencion("M1", [{
        "referencia": {"documento_id": "D8", "pagina": 1, "elemento_id": "B1"},
        "aporta": ["mencion"],
        "fragmento": DETALLE,
    }], valor=DETALLE), id="C2", variable="detalle_alfa", documentos=("D8",))


def fecha_del_hecho():
    return resultado(mencion("M1", [
        evidencia("D1", 2, "B1"),
        evidencia("D2", 4, "B2", "fecha_hecho"),
    ], valor="afección Alfa", fecha_hecho=fecha("6 de julio de 2020", "dia")), documentos=("D1", "D2"))


def gamma_fuera_de_rango():
    return resultado(mencion("M1", [{
        "referencia": {"documento_id": "D8", "pagina": 1, "elemento_id": "B2"},
        "aporta": ["mencion"],
        "fragmento": GAMMA_FUERA_RANGO,
    }], valor=125, unidad="u"), id="C2", variable="gamma", documentos=("D8",))


def gamma_legible_con_incidencia():
    gamma = resultado(mencion("M1", [evidencia("D4", 1, "B1")], valor=5, unidad="u"),
                      id="C2", variable="gamma", documentos=("D4",))
    gamma["cobertura"]["incidencias"] = [deepcopy(INCIDENCIA)]
    return gamma


def carga(entrada_cli, *campos):
    return {"version_esquema": "1", "clinica": entrada_cli.model_dump(mode="json"), "campos": list(campos)}


def campo(campo_id, estado_preparacion, incorporacion, **datos):
    return {
        "campo_id": campo_id,
        "estado_preparacion": estado_preparacion,
        "incorporacion": incorporacion,
        "diccionario_ref": "DS-01",
        "correspondencia_ref": None,
        "motivo_sin_correspondencia": None,
        "origenes": [],
        "valor_preparado": None,
        "validaciones_refs": [],
        "dependencias": [],
        "incidencias": [],
        **datos,
    }


def origen(resultado_id, mencion_id=None):
    return {"resultado_id": resultado_id, "mencion_id": mencion_id}


def incorporacion(estado, motivo=None, regla_ref=None):
    return {"estado": estado, "motivo": motivo, "regla_ref": regla_ref}


def dependencia(tipo, regla_ref, estado, motivo=None):
    return {
        "tipo": tipo, "regla_ref": regla_ref, "campo_origen_id": "alfa_presente",
        "estado": estado, "motivo": motivo,
    }


def fecha_preparada():
    return campo(
        "fecha_hecho", "validado", incorporacion("proponible"),
        origenes=[origen("C1", "M1")], valor_preparado="2020-07-06",
        correspondencia_ref="DS-01/fecha-del-hecho", validaciones_refs=["DS-01/fecha-de-calendario"],
    )


def alfa_preparada(valor):
    return campo(
        "alfa_presente", "validado", incorporacion("proponible"),
        origenes=[origen("C1", "M1")], valor_preparado=valor, correspondencia_ref="DS-01/Alfa-binaria",
    )


def alfa_sin_dato():
    return campo(
        "alfa_presente", "sin_dato", incorporacion("pendiente", "Sin valor para incorporar"),
        origenes=[origen("C1")], correspondencia_ref="DS-01/Alfa-binaria",
    )


def detalle_preparado(decision, *dependencias):
    return campo(
        "alfa_detalle", "validado", decision, origenes=[origen("C2", "M1")], valor_preparado=DETALLE,
        correspondencia_ref="DS-01/detalle-de-Alfa", validaciones_refs=["DS-01/longitud-maxima-40"],
        dependencias=list(dependencias),
    )
