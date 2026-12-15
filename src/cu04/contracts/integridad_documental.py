from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .documental import EntradaDocumental


type Ruta = tuple[str | int, ...]
EstadoEntrada = Literal[
    "procesado_sin_incidencias_detectadas",
    "procesado_con_incidencias",
    "sin_contenido_utilizable",
    "entrada_no_admitida",
]
EstadoDocumento = Literal["admitido", "rechazado"]
NaturalezaPagina = Literal["digital", "escaneado", "mixto", "no_determinada"]
EstadoPagina = Literal[
    "contenido_disponible",
    "recuperacion_limitada",
    "sin_texto_recuperado",
    "error_de_procesamiento",
]
ClaseElemento = Literal["texto", "descripcion"]


class ErrorIntegridad(ValueError):
    def __init__(self, ruta: Ruta, motivo: str):
        self.ruta = ruta
        super().__init__(f"{ruta}: {motivo}")


def comprobar_integridad(entrada: EntradaDocumental) -> None:
    """Comprueba procedencia, unicidad y atribución de contenido tras validar la estructura."""
    # DOC-001 §5.1.2, §5.2.3 y §5.2.5; CLI-001 §4 y §7.
    documentos: dict[str, dict[int, set[str]]] = {}
    for i, documento in enumerate(entrada.documentos):
        ruta_documento = ("documentos", i)
        if documento.id in documentos:
            raise ErrorIntegridad(ruta_documento + ("id",), "documento duplicado")

        paginas: dict[int, set[str]] = {}
        documentos[documento.id] = paginas
        for j, pagina in enumerate(documento.paginas):
            ruta_pagina = ruta_documento + ("paginas", j)
            if pagina.numero in paginas:
                raise ErrorIntegridad(ruta_pagina + ("numero",), "página duplicada")

            # DOC-001 §5.1.3 excluye el contenido atribuido a archivos rechazados.
            if documento.estado_validacion == "rechazado" and pagina.elementos:
                raise ErrorIntegridad(
                    ruta_pagina + ("elementos",),
                    "contenido recuperado atribuido a un documento rechazado",
                )

            elementos: set[str] = set()
            paginas[pagina.numero] = elementos
            for k, elemento in enumerate(pagina.elementos):
                if elemento.id in elementos:
                    raise ErrorIntegridad(
                        ruta_pagina + ("elementos", k, "id"), "elemento duplicado"
                    )
                elementos.add(elemento.id)

    # DOC-001 §4 exige localizar la incidencia hasta donde sea posible.
    for i, incidencia in enumerate(entrada.incidencias):
        referencia = incidencia.referencia
        if referencia is None:
            continue

        ruta = ("incidencias", i, "referencia")
        if referencia.documento_id not in documentos:
            raise ErrorIntegridad(ruta + ("documento_id",), "documento inexistente")

        if referencia.pagina is None:
            if referencia.elemento_id is not None or referencia.region is not None:
                raise ErrorIntegridad(ruta + ("pagina",), "falta la página de la referencia")
            continue

        paginas = documentos[referencia.documento_id]
        if referencia.pagina not in paginas:
            raise ErrorIntegridad(ruta + ("pagina",), "página inexistente en el documento")

        elementos = paginas[referencia.pagina]
        if referencia.elemento_id is not None and referencia.elemento_id not in elementos:
            raise ErrorIntegridad(ruta + ("elemento_id",), "elemento inexistente en la página")
