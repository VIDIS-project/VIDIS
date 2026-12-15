import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from math import isfinite
from typing import cast, get_args

from ..contrato import Ruta
from ..modelo_dataclasses import (
    EntradaDocumental,
    ErrorEstructura,
    Incidencia,
    ReferenciaDocumental,
    _campo,
    _comprobar_campos,
    _incidencia,
    _opcion,
    _opcional,
    _referencia,
    _registros,
    _tipo_exacto,
)
from .contrato import (
    DesenlaceBusqueda,
    EstadoClinico,
    EstadoEvaluacion,
    ParteSustentada,
    Polaridad,
    PrecisionFecha,
    RolMencion,
    Sujeto,
    TipoRelacion,
    comprobar_integridad,
)


@dataclass
class FechaDocumentada:
    expresion: str
    precision: PrecisionFecha


@dataclass
class Evidencia:
    referencia: ReferenciaDocumental
    fragmento: str
    aporta: list[ParteSustentada]
    fecha_documento: FechaDocumentada | None = None


@dataclass
class Mencion:
    id: str
    rol: RolMencion
    polaridad: Polaridad
    sujeto: Sujeto
    evidencias: list[Evidencia]
    valor: str | int | float | None = None
    unidad: str | None = None
    temporalidad: str | None = None
    fecha_hecho: FechaDocumentada | None = None


@dataclass
class Relacion:
    primera_id: str
    segunda_id: str
    tipo: TipoRelacion


@dataclass
class Cobertura:
    documentos_evaluados: list[str]
    incidencias: list[Incidencia] = field(default_factory=list)
    desenlace_busqueda: DesenlaceBusqueda | None = None


@dataclass
class ResultadoClinico:
    id: str
    variable_id: str
    cobertura: Cobertura
    definicion_ref: str | None = None
    evaluacion: EstadoEvaluacion = "evaluada"
    estado: EstadoClinico | None = None
    ambito_temporal: str | None = None
    seleccion_temporal_pendiente: bool = False
    motivo: str | None = None
    menciones: list[Mencion] = field(default_factory=list)
    relaciones: list[Relacion] = field(default_factory=list)


@dataclass
class SalidaClinica:
    entrada_documental_id: str
    resultados: list[ResultadoClinico]


def _fecha(datos: dict, clave: str, ruta: Ruta) -> FechaDocumentada | None:
    fecha = _opcional(datos, clave, dict, ruta)
    if fecha is None:
        return None
    ruta_fecha = ruta + (clave,)
    _comprobar_campos(fecha, FechaDocumentada, ruta_fecha)
    return FechaDocumentada(
        expresion=_campo(fecha, "expresion", str, ruta_fecha),
        precision=_opcion(fecha, "precision", get_args(PrecisionFecha), ruta_fecha),
    )


def _lista_texto(datos: dict, clave: str, ruta: Ruta) -> list[str]:
    return [
        _tipo_exacto(valor, str, ruta + (clave, i))
        for i, valor in enumerate(_campo(datos, clave, list, ruta))
    ]


def _registros_opcionales[T](
    datos: dict, clave: str, construir: Callable[[dict, Ruta], T], ruta: Ruta
) -> list[T]:
    return _registros(datos, clave, construir, ruta) if clave in datos else []


def _evidencia(datos: dict, ruta: Ruta) -> Evidencia:
    _comprobar_campos(datos, Evidencia, ruta)
    aporta = _lista_texto(datos, "aporta", ruta)
    for i, parte in enumerate(aporta):
        if parte not in get_args(ParteSustentada):
            raise ErrorEstructura(ruta + ("aporta", i), "parte sustentada desconocida")
    return Evidencia(
        referencia=_referencia(_campo(datos, "referencia", dict, ruta), ruta + ("referencia",)),
        fragmento=_campo(datos, "fragmento", str, ruta),
        aporta=cast(list[ParteSustentada], aporta),
        fecha_documento=_fecha(datos, "fecha_documento", ruta),
    )


def _mencion(datos: dict, ruta: Ruta) -> Mencion:
    _comprobar_campos(datos, Mencion, ruta)
    valor = datos.get("valor")
    if valor is not None and type(valor) not in (str, int, float):
        raise ErrorEstructura(ruta + ("valor",), "se esperaba texto o número")
    if type(valor) is float and not isfinite(valor):
        raise ErrorEstructura(ruta + ("valor",), "se esperaba un número finito")
    return Mencion(
        id=_campo(datos, "id", str, ruta),
        rol=_opcion(datos, "rol", get_args(RolMencion), ruta),
        polaridad=_opcion(datos, "polaridad", get_args(Polaridad), ruta),
        sujeto=_opcion(datos, "sujeto", get_args(Sujeto), ruta),
        evidencias=_registros(datos, "evidencias", _evidencia, ruta),
        valor=valor,
        unidad=_opcional(datos, "unidad", str, ruta),
        temporalidad=_opcional(datos, "temporalidad", str, ruta),
        fecha_hecho=_fecha(datos, "fecha_hecho", ruta),
    )


def _relacion(datos: dict, ruta: Ruta) -> Relacion:
    _comprobar_campos(datos, Relacion, ruta)
    return Relacion(
        primera_id=_campo(datos, "primera_id", str, ruta),
        segunda_id=_campo(datos, "segunda_id", str, ruta),
        tipo=_opcion(datos, "tipo", get_args(TipoRelacion), ruta),
    )


def _cobertura(datos: dict, ruta: Ruta) -> Cobertura:
    _comprobar_campos(datos, Cobertura, ruta)
    desenlace = datos.get("desenlace_busqueda")
    if desenlace is not None:
        desenlace = _opcion(datos, "desenlace_busqueda", get_args(DesenlaceBusqueda), ruta)
    return Cobertura(
        desenlace_busqueda=desenlace,
        documentos_evaluados=_lista_texto(datos, "documentos_evaluados", ruta),
        incidencias=_registros_opcionales(datos, "incidencias", _incidencia, ruta),
    )


def _resultado(datos: dict, ruta: Ruta) -> ResultadoClinico:
    _comprobar_campos(datos, ResultadoClinico, ruta)
    estado = None
    if datos.get("estado") is not None:
        estado = _opcion(datos, "estado", get_args(EstadoClinico), ruta)
    evaluacion: EstadoEvaluacion = "evaluada"
    if "evaluacion" in datos:
        evaluacion = _opcion(datos, "evaluacion", get_args(EstadoEvaluacion), ruta)
    pendiente = False
    if "seleccion_temporal_pendiente" in datos:
        pendiente = _campo(datos, "seleccion_temporal_pendiente", bool, ruta)
    return ResultadoClinico(
        id=_campo(datos, "id", str, ruta),
        variable_id=_campo(datos, "variable_id", str, ruta),
        cobertura=_cobertura(_campo(datos, "cobertura", dict, ruta), ruta + ("cobertura",)),
        definicion_ref=_opcional(datos, "definicion_ref", str, ruta),
        evaluacion=evaluacion,
        estado=estado,
        ambito_temporal=_opcional(datos, "ambito_temporal", str, ruta),
        seleccion_temporal_pendiente=pendiente,
        motivo=_opcional(datos, "motivo", str, ruta),
        menciones=_registros_opcionales(datos, "menciones", _mencion, ruta),
        relaciones=_registros_opcionales(datos, "relaciones", _relacion, ruta),
    )


def desde_datos(datos: object, documental: EntradaDocumental) -> SalidaClinica:
    datos = _tipo_exacto(datos, dict, ())
    _comprobar_campos(datos, SalidaClinica, ())
    salida = SalidaClinica(
        entrada_documental_id=_campo(datos, "entrada_documental_id", str, ()),
        resultados=_registros(datos, "resultados", _resultado, ()),
    )
    comprobar_integridad(salida, documental)
    return salida


def desde_json(datos: str, documental: EntradaDocumental) -> SalidaClinica:
    try:
        datos = json.loads(datos)
    except json.JSONDecodeError as error:
        motivo = f"JSON inválido en línea {error.lineno}, columna {error.colno}"
        raise ErrorEstructura((), motivo) from error
    return desde_datos(datos, documental)


def a_json(salida: SalidaClinica) -> str:
    return json.dumps(asdict(salida), ensure_ascii=False, allow_nan=False)
