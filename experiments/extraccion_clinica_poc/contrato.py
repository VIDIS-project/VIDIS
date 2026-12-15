"""Puerto del motor de extracción clínica y tipos del arnés de evaluación.

Este módulo define la interfaz que debe cumplir cualquier familia de motor
(reglas, LLM local, LLM alojado o híbrido) y los tipos con los que el arnés
registra qué se ejecutó y qué no. No implementa ninguna estrategia de
extracción: eso corresponde a los módulos de motores.

Los tipos de resultado clínico se reutilizan del contrato ya modelado en
``experiments.formato_intermedio_poc``. Este módulo no lo modifica ni añade
validaciones nuevas sobre él.

La distinción central es ``EstadoEjecucion``: un motor puede estar diseñado y
no haberse ejecutado nunca por falta de hardware o de autorización. El arnés
debe poder decir eso sin convertirlo en un cero, que se leería como un mal
resultado.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from src.cu04.diagnosticos import Codigo
from src.cu04.motor_extraccion import PuertoExtraccion

from experiments.formato_intermedio_poc.cli_rcp.modelo_dataclasses import ResultadoClinico
from experiments.formato_intermedio_poc.modelo_dataclasses import (
    EntradaDocumental,
    ReferenciaDocumental,
)

EstadoEjecucion = Literal[
    "ejecutado",
    "no_ejecutado_sin_hardware",
    "no_ejecutado_sin_autorizacion",
]

Dimension = Literal[
    "exactitud_verificable",
    "coste",
    "trazabilidad",
    "privacidad",
    "complejidad",
]

Madurez = Literal[
    "disenado",
    "probado_con_dobles",
    "evaluado_con_modelo_real",
]


class NoComprobado:
    """Marca de «este dato no se ha medido», distinta de ``None`` y de ``0``.

    Un cero en una tabla de resultados se lee como «midió y salió mal». Cuando
    la causa es que el motor no llegó a ejecutarse, la celda debe decirlo con
    una marca explícita y no con un número.
    """

    __slots__ = ()

    def __repr__(self) -> str:
        return "NO_COMPROBADO"

    def __bool__(self) -> bool:
        return False


NO_COMPROBADO = NoComprobado()


@dataclass(frozen=True)
class Definicion:
    """Definición clínica mínima que el motor recibe para una variable.

    No es la definición completa de la spec: es el subconjunto que un motor
    necesita para localizar menciones y decidir si puede evaluarlas. El motor
    no interpreta reglas médicas; solo busca los términos declarados.
    """

    id: str
    descripcion: str
    terminos: tuple[str, ...] = ()
    abreviaturas: tuple[str, ...] = ()
    ambito_temporal: str | None = None
    exige_valor: bool = False
    value_type: Literal["number", "integer", "string"] | None = None
    unit: str | None = None


@dataclass(frozen=True)
class EntradaMotor:
    """Entrada completa de una ejecución: documentos y selección de variables.

    ``variables`` en ``None`` representa una selección ausente. No es una
    lista vacía: una lista vacía significa «no hay variables que evaluar»,
    mientras que ``None`` significa «no se ha indicado qué evaluar» y debe
    bloquear la ejecución en lugar de devolver un resultado vacío que parezca
    una ausencia documentada.
    """

    entrada: EntradaDocumental
    variables: tuple[Definicion, ...] | None


@dataclass(frozen=True)
class SalidaMotor:
    """Lo que devuelve un motor, con su estado de ejecución explícito."""

    motor: str
    estado: EstadoEjecucion
    resultados: tuple[ResultadoClinico, ...] = ()
    bloqueado: bool = False
    motivo: str | None = None
    avisos: tuple[str, ...] = ()
    diagnosticos: tuple[tuple[int, Codigo], ...] = ()


class MotorExtraccion(PuertoExtraccion[EntradaMotor, SalidaMotor], Protocol):
    """Frontera histórica del arnés, con nombre para los informes."""

    nombre: str


@dataclass(frozen=True)
class CitaNoVerificada:
    """Cita cuyo fragmento no aparece literalmente en el bloque que dice citar.

    El contrato clínico comprueba que el documento, la página y el elemento
    existen, pero no coteja el texto del fragmento. Esta marca la produce el
    arnés, que sí puede hacerlo porque tiene la entrada documental a mano.
    """

    resultado_id: str
    mencion_id: str
    referencia: ReferenciaDocumental


@dataclass(frozen=True)
class InformeMotor:
    """Resultado de evaluar un motor sobre un caso concreto."""

    motor: str
    caso_id: str
    dimension: Dimension
    estado: EstadoEjecucion
    bloqueado: bool
    resultados: tuple[ResultadoClinico, ...] = ()
    desviaciones: tuple[str, ...] = ()
    citas_no_verificadas: tuple[CitaNoVerificada, ...] = field(default_factory=tuple)


__all__ = [
    "CitaNoVerificada",
    "Definicion",
    "Dimension",
    "EntradaMotor",
    "EstadoEjecucion",
    "InformeMotor",
    "Madurez",
    "MotorExtraccion",
    "NO_COMPROBADO",
    "NoComprobado",
    "SalidaMotor",
]
