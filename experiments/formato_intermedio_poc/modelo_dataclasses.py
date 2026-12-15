import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from typing import cast, get_args

from .contrato import (
    ClaseElemento,
    EstadoDocumento,
    EstadoEntrada,
    EstadoPagina,
    NaturalezaPagina,
    Ruta,
    comprobar_integridad,
)


@dataclass
class ReferenciaDocumental:
    documento_id: str
    pagina: int | None = None
    elemento_id: str | None = None
    region: str | None = None


@dataclass
class Incidencia:
    motivo: str
    efecto: str
    referencia: ReferenciaDocumental | None = None


@dataclass
class ElementoRecuperado:
    id: str
    clase: ClaseElemento
    contenido: str
    orden: int | None = None
    localizador: str | None = None


@dataclass
class Pagina:
    numero: int
    naturaleza: NaturalezaPagina
    estado: EstadoPagina
    elementos: list[ElementoRecuperado]


@dataclass
class Documento:
    id: str
    nombre_archivo: str
    estado_validacion: EstadoDocumento
    paginas: list[Pagina]
    numero_paginas: int | None = None


@dataclass
class EntradaDocumental:
    id: str
    estado_global: EstadoEntrada
    documentos: list[Documento]
    incidencias: list[Incidencia]


class ErrorEstructura(ValueError):
    def __init__(self, ruta: Ruta, motivo: str):
        self.ruta = ruta
        super().__init__(f"{ruta}: {motivo}")


def _comprobar_campos(datos: dict, modelo: type, ruta: Ruta) -> None:
    declarados = {campo.name for campo in fields(modelo)}
    for nombre in datos:
        if nombre not in declarados:
            raise ErrorEstructura(ruta + (nombre,), "propiedad desconocida")


def _tipo_exacto[T](valor: object, esperado: type[T], ruta: Ruta) -> T:
    if type(valor) is not esperado:
        raise ErrorEstructura(ruta, f"se esperaba {esperado.__name__}")
    return cast(T, valor)


def _campo[T](datos: dict, clave: str, esperado: type[T], ruta: Ruta) -> T:
    if clave not in datos:
        raise ErrorEstructura(ruta + (clave,), "campo obligatorio")
    return _tipo_exacto(datos[clave], esperado, ruta + (clave,))


def _opcional[T](datos: dict, clave: str, esperado: type[T], ruta: Ruta) -> T | None:
    valor = datos.get(clave)
    if valor is None:
        return None
    return _tipo_exacto(valor, esperado, ruta + (clave,))


def _opcion[T: str](datos: dict, clave: str, opciones: tuple[T, ...], ruta: Ruta) -> T:
    valor = _campo(datos, clave, str, ruta)
    if valor not in opciones:
        raise ErrorEstructura(ruta + (clave,), f"se esperaba una de {opciones}")
    return cast(T, valor)


def _registros[T](
    datos: dict, clave: str, construir: Callable[[dict, Ruta], T], ruta: Ruta
) -> list[T]:
    registros = _campo(datos, clave, list, ruta)
    ruta_lista = ruta + (clave,)
    return [
        construir(_tipo_exacto(registro, dict, ruta_lista + (i,)), ruta_lista + (i,))
        for i, registro in enumerate(registros)
    ]


def _comprobar_numero_pagina(numero: int, ruta: Ruta) -> None:
    # DOC-001 §4 numera las páginas físicas a partir de 1.
    if numero < 1:
        raise ErrorEstructura(ruta, "el número de página debe ser al menos 1")


def _referencia(datos: dict, ruta: Ruta) -> ReferenciaDocumental:
    _comprobar_campos(datos, ReferenciaDocumental, ruta)
    pagina = _opcional(datos, "pagina", int, ruta)
    if pagina is not None:
        _comprobar_numero_pagina(pagina, ruta + ("pagina",))
    return ReferenciaDocumental(
        documento_id=_campo(datos, "documento_id", str, ruta),
        pagina=pagina,
        elemento_id=_opcional(datos, "elemento_id", str, ruta),
        region=_opcional(datos, "region", str, ruta),
    )


def _incidencia(datos: dict, ruta: Ruta) -> Incidencia:
    _comprobar_campos(datos, Incidencia, ruta)
    datos_referencia = _opcional(datos, "referencia", dict, ruta)
    referencia = None
    if datos_referencia is not None:
        referencia = _referencia(datos_referencia, ruta + ("referencia",))
    return Incidencia(
        motivo=_campo(datos, "motivo", str, ruta),
        efecto=_campo(datos, "efecto", str, ruta),
        referencia=referencia,
    )


def _elemento(datos: dict, ruta: Ruta) -> ElementoRecuperado:
    _comprobar_campos(datos, ElementoRecuperado, ruta)
    return ElementoRecuperado(
        id=_campo(datos, "id", str, ruta),
        clase=_opcion(datos, "clase", get_args(ClaseElemento), ruta),
        contenido=_campo(datos, "contenido", str, ruta),
        orden=_opcional(datos, "orden", int, ruta),
        localizador=_opcional(datos, "localizador", str, ruta),
    )


def _pagina(datos: dict, ruta: Ruta) -> Pagina:
    _comprobar_campos(datos, Pagina, ruta)
    numero = _campo(datos, "numero", int, ruta)
    _comprobar_numero_pagina(numero, ruta + ("numero",))
    return Pagina(
        numero=numero,
        naturaleza=_opcion(datos, "naturaleza", get_args(NaturalezaPagina), ruta),
        estado=_opcion(datos, "estado", get_args(EstadoPagina), ruta),
        elementos=_registros(datos, "elementos", _elemento, ruta),
    )


def _documento(datos: dict, ruta: Ruta) -> Documento:
    _comprobar_campos(datos, Documento, ruta)
    return Documento(
        id=_campo(datos, "id", str, ruta),
        nombre_archivo=_campo(datos, "nombre_archivo", str, ruta),
        estado_validacion=_opcion(datos, "estado_validacion", get_args(EstadoDocumento), ruta),
        paginas=_registros(datos, "paginas", _pagina, ruta),
        numero_paginas=_opcional(datos, "numero_paginas", int, ruta),
    )


def desde_datos(datos: object) -> EntradaDocumental:
    datos = _tipo_exacto(datos, dict, ())
    _comprobar_campos(datos, EntradaDocumental, ())
    entrada = EntradaDocumental(
        id=_campo(datos, "id", str, ()),
        estado_global=_opcion(datos, "estado_global", get_args(EstadoEntrada), ()),
        documentos=_registros(datos, "documentos", _documento, ()),
        incidencias=_registros(datos, "incidencias", _incidencia, ()),
    )
    comprobar_integridad(entrada)
    return entrada


def desde_json(datos: str) -> EntradaDocumental:
    try:
        objeto = json.loads(datos)
    except json.JSONDecodeError as error:
        motivo = f"JSON inválido en línea {error.lineno}, columna {error.colno}"
        raise ErrorEstructura((), motivo) from error
    return desde_datos(objeto)


def a_json(entrada: EntradaDocumental) -> str:
    return json.dumps(asdict(entrada), ensure_ascii=False)
