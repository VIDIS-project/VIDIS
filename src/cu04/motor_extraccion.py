"""Puerto de propuestas clínicas sobre los contratos promovidos en #29."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import Field, PrivateAttr

from .diagnosticos import Codigo

from .contracts.clinico import DesenlaceBusqueda, Mencion, MencionPropuestaTexto, PistaColeccion, PistaRevision, PistaTexto, Relacion
from .contracts.documental import BloqueTexto, ElementoRecuperado, EntradaColeccion, EntradaTexto, EntregaDocumental, Modelo, ReferenciaBloqueTexto, ReferenciaDocumental


class PuertoExtraccion[Entrada, Salida](Protocol):
    def extraer(self, entrada: Entrada, /) -> Salida: ...


@dataclass(frozen=True)
class Definicion:
    """Criterios de la selección, fijados por CLI-001 antes de consultar al motor.

    Una etiqueta ajena solo justifica una exclusión si DOC-001 vincula la
    región a ese bloque y el motor declara haber examinado el bloque completo.
    """

    id: str
    referencia: str
    criterios: dict
    ambito_temporal: str | None = None
    exige_valor: bool = True
    requiere_cobertura_completa: bool = False
    etiquetas_ajenas: tuple[str, ...] = ()


@dataclass(frozen=True)
class EntradaMotor:
    entrada: EntregaDocumental
    variables: tuple[Definicion, ...]
    origen_pdf: tuple[Path, ...] = ()
    huella_catalogo: str | None = None


class PropuestaVariable(Modelo):
    """Bloques examinados completos y menciones provisionales por variable.

    Un bloque truncado se declara en `bloques_parciales`. Una búsqueda con
    fallo recuperable devuelve los bloques examinados y las menciones que el
    motor puede documentar. Para un fallo sin entrega válida, lanza un error.
    """

    variable_id: str
    desenlace_busqueda: DesenlaceBusqueda
    bloques_evaluados: list[ReferenciaDocumental]
    bloques_parciales: list[ReferenciaDocumental] = Field(default_factory=list)
    menciones: list[Mencion] = Field(default_factory=list)
    relaciones: list[Relacion] = Field(default_factory=list)
    seleccion_temporal_pendiente: bool = False
    motivo_contextual: str | None = None
    _recuperar_pistas: bool = PrivateAttr(default=False)
    _bloques_enviados: tuple[dict, ...] = PrivateAttr(default=())
    _asistida: bool = PrivateAttr(default=False)
    _pistas_revision: tuple[PistaRevision | PistaColeccion | PistaTexto, ...] = PrivateAttr(default=())
    _diagnosticos: tuple[Codigo, ...] = PrivateAttr(default=())


class PropuestaVariableTexto(PropuestaVariable):
    bloques_evaluados: list[ReferenciaBloqueTexto]
    bloques_parciales: list[ReferenciaBloqueTexto] = Field(default_factory=list)
    menciones: list[MencionPropuestaTexto] = Field(default_factory=list)


class PresupuestoColeccion(ValueError):
    """El presupuesto no permite enviar bloques con los tipos recuperables."""


class MotorExtraccion(PuertoExtraccion[EntradaMotor, tuple[PropuestaVariable, ...]], Protocol):
    """Genera una propuesta por cada variable solicitada."""



def bloques_evaluables(entrada: EntregaDocumental):
    """Texto recuperado de documentos admitidos, incluso en páginas limitadas."""
    if isinstance(entrada, EntradaTexto):
        for bloque in entrada.bloques:
            yield None, None, bloque
        return
    if isinstance(entrada, EntradaColeccion):
        for fuente in entrada.fuentes:
            if fuente.tipo == "texto":
                yield None, None, fuente.bloque
            else:
                yield from _bloques_pdf((fuente.documento,))
        return
    yield from _bloques_pdf(entrada.documentos)


def _bloques_pdf(documentos):
    for documento in documentos:
        if documento.estado_validacion != "admitido":
            continue
        for pagina in documento.paginas:
            for bloque in pagina.elementos:
                if bloque.clase == "texto" and bloque.contenido.strip():
                    yield documento.id, pagina.numero, bloque


type BloqueEvaluable = tuple[str | None, int | None, BloqueTexto | ElementoRecuperado]


def planificar_coleccion(
    evaluables: list[BloqueEvaluable], presupuesto: int,
) -> tuple[list[BloqueEvaluable], dict[str, tuple[int, int]]]:
    """Devuelve prefijos por fuente y sus recuentos de bloques omitidos y disponibles."""
    fuentes: dict[str, list[BloqueEvaluable]] = defaultdict(list)
    for referencia in evaluables:
        documento, _, bloque = referencia
        fuentes[documento or bloque.id].append(referencia)

    prefijos: dict[str, list[BloqueEvaluable]] = {fuente: [] for fuente in fuentes}
    activos = dict(fuentes)
    while activos:
        for fuente, bloques in tuple(activos.items()):
            prefijo = prefijos[fuente]
            siguiente = bloques[len(prefijo)]
            coste = len(siguiente[2].contenido)
            if coste > presupuesto:
                del activos[fuente]
                continue
            prefijo.append(siguiente)
            presupuesto -= coste
            if len(prefijo) == len(bloques):
                del activos[fuente]

    elegidos = [bloque for prefijo in prefijos.values() for bloque in prefijo]
    if not elegidos or {doc is None for doc, _, _ in elegidos} != {doc is None for doc, _, _ in evaluables}:
        raise PresupuestoColeccion()

    omitidos = {
        fuente: (len(bloques) - len(prefijos[fuente]), len(bloques))
        for fuente, bloques in fuentes.items() if len(prefijos[fuente]) < len(bloques)
    }
    return elegidos, omitidos
