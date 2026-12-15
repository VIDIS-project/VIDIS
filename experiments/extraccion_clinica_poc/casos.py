"""Documentos sintéticos S1–S12 y constructores del catálogo de casos.

Este módulo aporta el sustrato documental del catálogo de evaluación: doce
documentos ficticios con el vocabulario de la spec (afección Alfa, afección
Delta, fármaco Beta, marcador Gamma, prueba Épsilon y abreviatura AX). No
contiene reglas médicas ni resultados esperados: los casos evaluables se
declaran en las fases posteriores del catálogo.

Todo se construye con ``documento()``, ``pagina()``, ``bloque()``, ``entrada()``
e ``incidencia()``. Los documentos no se escriben como diccionarios literales
completos: así se evita repetir la estructura del contrato en cada escenario y
se puede componer una entrada con un subconjunto de documentos o con una
variante de página sin copiar el resto.

Los documentos base cubren los escenarios de la spec y sirven de sustrato
compartido. Cuando un caso necesita una página distinta (por ejemplo, una
región ilegible sin el valor legible de al lado), se compone una variante con
los mismos constructores en lugar de duplicar el documento completo.
"""

from __future__ import annotations

from collections.abc import Sequence

from experiments.formato_intermedio_poc.contrato import (
    ClaseElemento,
    EstadoDocumento,
    EstadoEntrada,
    EstadoPagina,
    NaturalezaPagina,
)
from experiments.formato_intermedio_poc.modelo_dataclasses import (
    Documento,
    ElementoRecuperado,
    EntradaDocumental,
    Incidencia,
    Pagina,
    ReferenciaDocumental,
)


def bloque(
    id: str,
    contenido: str,
    *,
    clase: ClaseElemento = "texto",
    orden: int | None = None,
    localizador: str | None = None,
) -> ElementoRecuperado:
    """Construye un elemento recuperado con su contenido y su procedencia."""
    return ElementoRecuperado(
        id=id,
        clase=clase,
        contenido=contenido,
        orden=orden,
        localizador=localizador,
    )


def pagina(
    numero: int,
    bloques: Sequence[ElementoRecuperado] = (),
    *,
    naturaleza: NaturalezaPagina = "digital",
    estado: EstadoPagina = "contenido_disponible",
) -> Pagina:
    """Construye una página con sus bloques y su estado de lectura."""
    return Pagina(
        numero=numero,
        naturaleza=naturaleza,
        estado=estado,
        elementos=list(bloques),
    )


def documento(
    id: str,
    paginas: Sequence[Pagina],
    *,
    nombre_archivo: str | None = None,
    estado_validacion: EstadoDocumento = "admitido",
) -> Documento:
    """Construye un documento admitido o rechazado a partir de sus páginas."""
    paginas = list(paginas)
    return Documento(
        id=id,
        nombre_archivo=nombre_archivo or f"{id}.pdf",
        estado_validacion=estado_validacion,
        paginas=paginas,
        numero_paginas=len(paginas),
    )


def incidencia(
    motivo: str,
    efecto: str,
    *,
    documento_id: str | None = None,
    pagina: int | None = None,
    elemento_id: str | None = None,
    region: str | None = None,
) -> Incidencia:
    """Construye una incidencia de DOC-001 con referencia opcional."""
    referencia = None
    if documento_id is not None:
        referencia = ReferenciaDocumental(
            documento_id=documento_id,
            pagina=pagina,
            elemento_id=elemento_id,
            region=region,
        )
    return Incidencia(motivo=motivo, efecto=efecto, referencia=referencia)


def entrada(
    id: str,
    documentos: Sequence[Documento],
    *,
    estado_global: EstadoEntrada = "procesado_con_incidencias",
    incidencias: Sequence[Incidencia] = (),
) -> EntradaDocumental:
    """Construye una entrada documental con su estado global e incidencias."""
    return EntradaDocumental(
        id=id,
        estado_global=estado_global,
        documentos=list(documentos),
        incidencias=list(incidencias),
    )


# S1 · Afirmación diagnóstica, administración de Beta y valor de Gamma.
S1 = documento(
    "S1",
    [
        pagina(
            1,
            [
                bloque("B1", "Diagnóstico confirmado de afección Alfa y afección Delta."),
                bloque("B2", "El 12 de febrero de 2025 se administró una dosis de fármaco Beta."),
                bloque("B3", "El 1 de mayo de 2025, marcador Gamma: 8 unidades."),
            ],
        )
    ],
)

# S2 · Negación explícita y repetición de la administración de Beta.
S2 = documento(
    "S2",
    [
        pagina(
            1,
            [
                bloque("B1", "El paciente no presenta afección Alfa."),
                bloque(
                    "B2",
                    "El 12 de febrero de 2025 se administró una dosis de fármaco Beta. "
                    "Se reproduce el mismo episodio descrito en S1.",
                ),
            ],
        )
    ],
)

# S3 · Sospecha que no confirma el diagnóstico.
S3 = documento(
    "S3",
    [pagina(1, [bloque("B1", "Sospecha de afección Alfa; pendiente de estudio.")])],
)

# S4 · Hipótesis expresada como «no se descarta».
S4 = documento(
    "S4",
    [pagina(1, [bloque("B1", "No se descarta afección Alfa.")])],
)

# S5 · Antecedente histórico y negación en la valoración actual.
S5 = documento(
    "S5",
    [
        pagina(
            1,
            [
                bloque(
                    "B1",
                    "Antecedente de afección Alfa en 2019. "
                    "En la valoración de 2026 no presenta afección Alfa.",
                )
            ],
        )
    ],
)

# S6 · Mención atribuida a un familiar, no al paciente.
S6 = documento(
    "S6",
    [pagina(1, [bloque("B1", "Antecedentes familiares: la madre presenta afección Alfa.")])],
)

# S7 · Valor de Gamma de 2024 y abreviatura sin resolver.
S7 = documento(
    "S7",
    [
        pagina(
            1,
            [
                bloque("B1", "El 1 de mayo de 2024, marcador Gamma: 5 unidades."),
                bloque("B2", "AX consta en antecedentes."),
            ],
        )
    ],
)

# S8 · Formulario con casilla sin marcar y abreviatura resuelta en el informe.
S8 = documento(
    "S8",
    [
        pagina(
            1,
            [bloque("B1", "Formulario de antecedentes: casilla de afección Alfa sin marcar.")],
        ),
        pagina(
            2,
            [
                bloque("B1", "En este informe, AX significa afección Alfa."),
                bloque("B2", "Diagnóstico confirmado de AX."),
            ],
        ),
    ],
)

# S9 · Afirmación con fecha común y tres bloques de tratamiento con Beta.
S9 = documento(
    "S9",
    [
        pagina(1, [bloque("B1", "El 3 de marzo de 2026 se confirma afección Alfa.")]),
        pagina(
            2,
            [
                bloque("B1", "Se prescribe fármaco Beta el 1 de enero de 2025."),
                bloque("B2", "Se administra fármaco Beta el 2 de enero de 2025."),
                bloque("B3", "Antecedente de tratamiento con fármaco Beta en 2020."),
            ],
        ),
    ],
)

# S10 · Negación con la misma fecha que la afirmación de S9.
S10 = documento(
    "S10",
    [pagina(1, [bloque("B1", "El 3 de marzo de 2026 se descarta afección Alfa.")])],
)

# S11 · Fecha del hecho distinta de la fecha del informe y prueba Épsilon.
S11 = documento(
    "S11",
    [
        pagina(
            1,
            [
                bloque(
                    "B1",
                    "Diagnóstico de afección Alfa realizado el 4 de abril de 2021. "
                    "Informe fechado el 10 de junio de 2026.",
                ),
                bloque("B2", "Resultado de la prueba Épsilon: pendiente de revisión."),
            ],
        )
    ],
)

# S12 · Afirmación con la fecha remitida a otro documento y página con error.
S12 = documento(
    "S12",
    [
        pagina(
            1,
            [
                bloque(
                    "B1",
                    "Diagnóstico confirmado de afección Alfa. "
                    "Fecha del diagnóstico indicada en S11.",
                )
            ],
        ),
        pagina(2, [], naturaleza="no_determinada", estado="error_de_procesamiento"),
    ],
)


DOCUMENTOS: dict[str, Documento] = {
    "S1": S1,
    "S2": S2,
    "S3": S3,
    "S4": S4,
    "S5": S5,
    "S6": S6,
    "S7": S7,
    "S8": S8,
    "S9": S9,
    "S10": S10,
    "S11": S11,
    "S12": S12,
}


__all__ = [
    "DOCUMENTOS",
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7",
    "S8",
    "S9",
    "S10",
    "S11",
    "S12",
    "bloque",
    "documento",
    "entrada",
    "incidencia",
    "pagina",
]
