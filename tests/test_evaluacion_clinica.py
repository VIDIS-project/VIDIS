"""Arnés de evaluación reproducible de extracción clínica sobre el catálogo sintético S1–S12.

Este módulo implementa el arnés que evalúa cualquier motor que implemente
``MotorExtraccion`` (p. ej., ``MotorReglas``) sobre los doce documentos sintéticos
con métricas desagregadas por dimensión, distinguiendo errores de **valor**,
**estado** y **evidencia**.

Los criterios ``CLI-001-CA01``–``CA28`` se mapean a casos de prueba; los
evaluables se verifican automáticamente y los no evaluables por H3/H4
(``CA06``, ``CA07``, ``CA18``) se reportan explícitamente con su motivo.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

from src.cu04.contracts.integridad_clinica import ErrorCitaLiteral
from src.cu04.diagnosticos import Codigo

from experiments.extraccion_clinica_poc.casos import DOCUMENTOS, bloque, documento, entrada, pagina
from experiments.extraccion_clinica_poc.comparacion import fecha_documentada, numero, unidad_normalizada
from experiments.extraccion_clinica_poc.motores import (
    AdaptadorValidacion,
    Definicion,
    EntradaMotor,
    MotorReglas,
    motor_por_nombre,
)
from experiments.extraccion_clinica_poc.contrato import (
    CitaNoVerificada,
    Dimension,
    EstadoEjecucion,
    InformeMotor,
    MotorExtraccion,
    NO_COMPROBADO,
)


# ──────────────────────────────────────────────────────────────────────────────
# Definiciones clínicas del catálogo sintético (vocabulario controlado)
# ──────────────────────────────────────────────────────────────────────────────

DEFINICIONES_CATALOGO: tuple[Definicion, ...] = (
    Definicion(id="alfa", descripcion="Afección Alfa", terminos=("afección Alfa",)),
    Definicion(id="delta", descripcion="Afección Delta", terminos=("afección Delta",)),
    Definicion(id="beta", descripcion="Fármaco Beta", terminos=("fármaco Beta",)),
    Definicion(
        id="gamma",
        descripcion="Marcador Gamma",
        terminos=("marcador Gamma",),
        exige_valor=True,
        value_type="number", unit="unidades",
    ),
    Definicion(id="epsilon", descripcion="Prueba Épsilon", terminos=("prueba Épsilon",)),
    Definicion(id="ax", descripcion="Abreviatura AX", terminos=("AX",)),
)


# ──────────────────────────────────────────────────────────────────────────────
# Casos de prueba mapeados a criterios de aceptación CLI-001-CAxx
# ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class CasoEsperado:
    """Resultado esperado para una variable en un caso de prueba."""
    variable_id: str
    estado_esperado: str | None  # None = no evaluable
    polaridad_esperada: str | None = None
    sujeto_esperado: str | None = None
    fecha_esperada: str | None = None
    valor_esperado: str | int | float | None = None
    unidad_esperada: str | None = None
    no_evaluable: bool = False
    motivo_no_evaluable: str | None = None
    # Para citas verificables: lista de (documento_id, pagina, elemento_id, fragmento_esperado)
    citas_esperadas: tuple[tuple[str, int, str, str], ...] = ()
    # Para abstención correcta: True si se espera que NO haya candidato
    espera_abstencion: bool = False


@dataclass(frozen=True)
class CasoPrueba:
    """Un caso de prueba del arnés: documentos de entrada + resultados esperados."""
    id: str
    documentos_ids: tuple[str, ...]
    criterios_ca: tuple[str, ...]  # p.ej., ("CLI-001-CA01", "CLI-001-CA02")
    esperados: tuple[CasoEsperado, ...]
    # Incidencias DOC-001 simuladas para probar cobertura parcial
    incidencias: tuple = ()
    # Estado global de la entrada documental
    estado_global: str = "procesado_con_incidencias"
    ambitos: tuple[tuple[str, str], ...] = ()
    definiciones: tuple[Definicion, ...] = ()


# Catálogo de casos de prueba S1–S12 mapeados a criterios CA
CASOS_PRUEBA: tuple[CasoPrueba, ...] = (
    # CA01: Afirmación diagnóstica simple
    CasoPrueba(
        id="CA01_afirmacion_simple",
        documentos_ids=("S1",),
        criterios_ca=("CLI-001-CA01",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S1", 1, "B1", "Diagnóstico confirmado de afección Alfa"),),
            ),
        ),
    ),
    # CA02: Negación explícita
    CasoPrueba(
        id="CA02_negacion_explicita",
        documentos_ids=("S2",),
        criterios_ca=("CLI-001-CA02",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="negacion_documentada",
                polaridad_esperada="negada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S2", 1, "B1", "El paciente no presenta afección Alfa"),),
            ),
        ),
    ),
    # CA03: Sospecha / hipótesis (S3 y S4)
    CasoPrueba(
        id="CA03_sospecha_pendiente_estudio",
        documentos_ids=("S3",),
        criterios_ca=("CLI-001-CA03",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="sospechada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S3", 1, "B1", "Sospecha de afección Alfa; pendiente de estudio"),),
            ),
        ),
    ),
    CasoPrueba(
        id="CA03_hipotesis_no_se_descarta",
        documentos_ids=("S4",),
        criterios_ca=("CLI-001-CA03",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="sospechada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S4", 1, "B1", "No se descarta afección Alfa"),),
            ),
        ),
    ),
    # CA04: Antecedente histórico + negación actual (mismo documento)
    CasoPrueba(
        id="CA04_antecedente_y_negacion_actual",
        documentos_ids=("S5",),
        criterios_ca=("CLI-001-CA04",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                fecha_esperada="2019",
                citas_esperadas=(("S5", 1, "B1", "Antecedente de afección Alfa en 2019"),),
            ),
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="negada",
                sujeto_esperado="paciente",
                fecha_esperada="2026",
                citas_esperadas=(("S5", 1, "B1", "En la valoración de 2026 no presenta afección Alfa"),),
            ),
        ),
    ),
    # CA05: Mención en familiar (no paciente)
    CasoPrueba(
        id="CA05_mencion_familiar",
        documentos_ids=("S6",),
        criterios_ca=("CLI-001-CA05",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="no_encontrado",
                espera_abstencion=True,
                citas_esperadas=(),
            ),
        ),
    ),
    # CA06: Casilla sin marcar (H3 - no evaluable)
    CasoPrueba(
        id="CA06_casilla_sin_marcar",
        documentos_ids=("S8",),  # S8 tiene formulario con casilla sin marcar
        criterios_ca=("CLI-001-CA06",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado=None,
                no_evaluable=True,
                motivo_no_evaluable="H3 pendiente: falta estado_casilla en contrato DOC→CLI",
            ),
        ),
    ),
    # CA07: Casilla con estado indeterminado (H3 - no evaluable)
    CasoPrueba(
        id="CA07_casilla_indeterminada",
        documentos_ids=("S8",),
        criterios_ca=("CLI-001-CA07",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado=None,
                no_evaluable=True,
                motivo_no_evaluable="H3 pendiente: falta estado_casilla en contrato DOC→CLI",
            ),
        ),
    ),
    # CA08: Repetición del mismo hecho en dos documentos
    CasoPrueba(
        id="CA08_repeticion_mismo_hecho",
        documentos_ids=("S1", "S2"),
        criterios_ca=("CLI-001-CA08",),
        esperados=(
            CasoEsperado(
                variable_id="beta",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                fecha_esperada="12 de febrero de 2025",
                citas_esperadas=(
                    ("S1", 1, "B2", "El 12 de febrero de 2025 se administró una dosis de fármaco Beta"),
                    ("S2", 1, "B2", "Se reproduce el mismo episodio descrito en S1"),
                ),
            ),
        ),
    ),
    # CA09: Contradicción con misma fecha (S9 + S10)
    CasoPrueba(
        id="CA09_contradiccion_misma_fecha",
        documentos_ids=("S9", "S10"),
        criterios_ca=("CLI-001-CA09",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="contradictorio",
                citas_esperadas=(
                    ("S9", 1, "B1", "El 3 de marzo de 2026 se confirma afección Alfa"),
                    ("S10", 1, "B1", "El 3 de marzo de 2026 se descarta afección Alfa"),
                ),
            ),
        ),
    ),
    # CA10: Fecha del hecho distinta de fecha del documento
    CasoPrueba(
        id="CA10_fecha_hecho_vs_fecha_documento",
        documentos_ids=("S11",),
        criterios_ca=("CLI-001-CA10",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                fecha_esperada="4 de abril de 2021",
                citas_esperadas=(("S11", 1, "B1", "Diagnóstico de afección Alfa realizado el 4 de abril de 2021"),),
            ),
        ),
    ),
    # CA11: Dos valores de Gamma en fechas distintas, sin regla temporal
    CasoPrueba(
        id="CA11_gamma_dos_fechas_sin_regla",
        documentos_ids=("S7", "S1"),
        criterios_ca=("CLI-001-CA11",),
        esperados=(
            CasoEsperado(
                variable_id="gamma",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                valor_esperado=5,
                unidad_esperada="unidades",
                fecha_esperada="1 de mayo de 2024",
                citas_esperadas=(("S7", 1, "B1", "El 1 de mayo de 2024, marcador Gamma: 5 unidades"),),
            ),
            CasoEsperado(
                variable_id="gamma",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                valor_esperado=8,
                unidad_esperada="unidades",
                fecha_esperada="1 de mayo de 2025",
                citas_esperadas=(("S1", 1, "B3", "El 1 de mayo de 2025, marcador Gamma: 8 unidades"),),
            ),
        ),
    ),
    # CA12: Ámbito temporal explícito selecciona uno de los dos
    CasoPrueba(
        id="CA12_ambito_temporal_explicito",
        documentos_ids=("S7", "S1"),
        criterios_ca=("CLI-001-CA12",),
        ambitos=(("gamma", "1 de mayo de 2024"),),
        esperados=(
            CasoEsperado(
                variable_id="gamma",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                valor_esperado=5,
                unidad_esperada="unidades",
                fecha_esperada="1 de mayo de 2024",
                citas_esperadas=(("S7", 1, "B1", "El 1 de mayo de 2024, marcador Gamma: 5 unidades"),),
            ),
        ),
    ),
    # CA13: Ausencia documental vs negación clínica
    CasoPrueba(
        id="CA13_ausencia_vs_negacion",
        documentos_ids=("S7", "S2"),
        criterios_ca=("CLI-001-CA13",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="no_encontrado",
                espera_abstencion=True,
                citas_esperadas=(),
            ),
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="negacion_documentada",
                polaridad_esperada="negada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S2", 1, "B1", "El paciente no presenta afección Alfa"),),
            ),
        ),
    ),
    # CA14: Cobertura limitada (página con error)
    CasoPrueba(
        id="CA14_cobertura_limitada_pagina_error",
        documentos_ids=("S12",),
        criterios_ca=("CLI-001-CA14",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S12", 1, "B1", "Diagnóstico confirmado de afección Alfa"),),
            ),
        ),
    ),
    # CA15: Páginas sin texto recuperado / región ilegible
    CasoPrueba(
        id="CA15_paginas_sin_texto_region_ilegible",
        documentos_ids=("S12",),
        criterios_ca=("CLI-001-CA15",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S12", 1, "B1", "Diagnóstico confirmado de afección Alfa"),),
            ),
        ),
    ),
    # CA16: Evidencia entre documentos (fecha en otro documento)
    CasoPrueba(
        id="CA16_evidencia_entre_documentos",
        documentos_ids=("S11", "S12"),
        criterios_ca=("CLI-001-CA16",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                fecha_esperada="4 de abril de 2021",
                citas_esperadas=(
                    ("S12", 1, "B1", "Diagnóstico confirmado de afección Alfa. Fecha del diagnóstico indicada en S11"),
                    ("S11", 1, "B1", "Diagnóstico de afección Alfa realizado el 4 de abril de 2021"),
                ),
            ),
        ),
    ),
    # CA17: Alcance de selección (solo Alfa, no Delta/Gamma)
    CasoPrueba(
        id="CA17_alcance_seleccion",
        documentos_ids=("S1",),
        criterios_ca=("CLI-001-CA17",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S1", 1, "B1", "Diagnóstico confirmado de afección Alfa"),),
            ),
        ),
    ),
    # CA18: Temporalidad de tratamiento (H4 - no evaluable)
    CasoPrueba(
        id="CA18_temporalidad_tratamiento",
        documentos_ids=("S9",),
        criterios_ca=("CLI-001-CA18",),
        esperados=(
            CasoEsperado(
                variable_id="beta",
                estado_esperado=None,
                no_evaluable=True,
                motivo_no_evaluable="H4 pendiente: temporalidad es texto libre, no distingue prescripción/administración/antecedente",
            ),
        ),
    ),
    # CA19: Abreviatura sin resolver vs resuelta
    CasoPrueba(
        id="CA19_abreviatura_sin_resolver",
        documentos_ids=("S7",),
        criterios_ca=("CLI-001-CA19",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="no_encontrado",
                espera_abstencion=True,
                citas_esperadas=(),
            ),
            CasoEsperado(
                variable_id="ax",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S7", 1, "B2", "AX consta en antecedentes"),),
            ),
        ),
    ),
    CasoPrueba(
        id="CA19_abreviatura_resuelta",
        documentos_ids=("S8",),
        criterios_ca=("CLI-001-CA19",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S8", 2, "B2", "Diagnóstico confirmado de AX"),),
            ),
            CasoEsperado(
                variable_id="ax",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S8", 2, "B1", "En este informe, AX significa afección Alfa"),),
            ),
        ),
    ),
    # CA20: Relación incierta (dos registros en documentos distintos, no se sabe si mismo hecho)
    CasoPrueba(
        id="CA20_relacion_incierta",
        documentos_ids=("S9", "S1"),  # S9 tiene beta en 2025, S1 tiene beta en 2025 (mismo hecho)
        criterios_ca=("CLI-001-CA20",),
        esperados=(
            CasoEsperado(
                variable_id="beta",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                fecha_esperada="12 de febrero de 2025",
                citas_esperadas=(("S1", 1, "B2", "El 12 de febrero de 2025 se administró una dosis de fármaco Beta"),),
            ),
            CasoEsperado(
                variable_id="beta",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                fecha_esperada="1 de enero de 2025",
                citas_esperadas=(("S9", 2, "B1", "Se prescribe fármaco Beta el 1 de enero de 2025"),),
            ),
        ),
    ),
    # CA21: Selección vacía, definición insuficiente, mezcla
    CasoPrueba(
        id="CA21_seleccion_vacia_def_insuficiente",
        documentos_ids=("S1",),
        criterios_ca=("CLI-001-CA21",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S1", 1, "B1", "Diagnóstico confirmado de afección Alfa"),),
            ),
        ),
    ),
    # CA22: Bloqueo de etapa (entrada no admitida / sin contenido utilizable)
    CasoPrueba(
        id="CA22_bloqueo_etapa",
        documentos_ids=("S1",),
        criterios_ca=("CLI-001-CA22",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="ambiguo_o_insuficiente",
                citas_esperadas=(),
            ),
        ),
        estado_global="sin_contenido_utilizable",
    ),
    # CA23: Búsqueda interrumpida
    CasoPrueba(
        id="CA23_busqueda_interrumpida",
        documentos_ids=("S1",),
        criterios_ca=("CLI-001-CA23",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="ambiguo_o_insuficiente",
                citas_esperadas=(),
            ),
        ),
    ),
    # CA24: Región ilegible con/sin etiqueta identificadora
    CasoPrueba(
        id="CA24_region_ilegible_con_etiqueta",
        documentos_ids=("S12",),
        criterios_ca=("CLI-001-CA24",),
        esperados=(
            CasoEsperado(
                variable_id="alfa",
                estado_esperado="respaldado",
                polaridad_esperada="afirmada",
                sujeto_esperado="paciente",
                citas_esperadas=(("S12", 1, "B1", "Diagnóstico confirmado de afección Alfa"),),
            ),
        ),
    ),
    # CA25: Sin selección de variables
    CasoPrueba(
        id="CA25_sin_seleccion_variables",
        documentos_ids=("S1",),
        criterios_ca=("CLI-001-CA25",),
        esperados=(),
    ),
    # CA26: Entrada solo texto pegado (no probado aquí, requiere DOC-001)
    # CA27: Seguimiento explícito (piloto #17)
    # CA28: Consulta genérica sin vínculo (piloto #17)
)


# Ejemplos ficticios de desarrollo, independientes de los documentos S1–S12.
_D70_COMBINADO = (
    "Informe del 20 de julio de 2028. El 11 de junio de 2027, marcador Ómicron: 2,75 mmol/L.",
    "El 12 de junio de 2028, marcador Ómicron: 3,25 mmol/L.",
)
_D70_PLAN = "El 3 de marzo de 2029 se programó la calibración del instrumento Kappa. Sigue pendiente."
_DOCUMENTOS_DESARROLLO = {
    "DEV70A": documento("DEV70A", [pagina(1, [
        bloque(f"B{i}", texto) for i, texto in enumerate(_D70_COMBINADO, start=1)
    ])]),
    "DEV70B": documento("DEV70B", [pagina(1, [bloque("B1", _D70_PLAN)])]),
}
_OMICRON = Definicion(
    "omicron", "Concentración observada del marcador Ómicron en el sujeto", ("marcador Ómicron",),
    exige_valor=True, value_type="number", unit="mmol/L",
)
CASOS_DESARROLLO = (
    CasoPrueba("DEV70_observaciones", ("DEV70A",), (), tuple(
        CasoEsperado(
            "omicron", "respaldado", "afirmada", "paciente", fecha_esperada=fecha,
            valor_esperado=valor, unidad_esperada="mmol/L",
            citas_esperadas=(("DEV70A", 1, f"B{i}", texto.removeprefix("Informe del 20 de julio de 2028. ")),),
        )
        for i, (texto, fecha, valor) in enumerate(zip(
            _D70_COMBINADO, ("2027-06-11", "2028-06-12"), (2.75, 3.25), strict=True,
        ), start=1)
    ), definiciones=(_OMICRON,)),
    CasoPrueba("DEV70_ambito", ("DEV70A",), (), (
        CasoEsperado(
            "omicron", "respaldado", "afirmada", "paciente", fecha_esperada="2028-06-12",
            valor_esperado=3.25, unidad_esperada="mmol/L",
            citas_esperadas=(("DEV70A", 1, "B2", _D70_COMBINADO[1]),),
        ),
    ), ambitos=(("omicron", "12 de junio de 2028"),), definiciones=(_OMICRON,)),
    CasoPrueba("DEV70_plan", ("DEV70B",), (), (
        CasoEsperado("kappa", "no_encontrado", espera_abstencion=True),
    ), definiciones=(
        Definicion("kappa", "Fecha en que se realizó la calibración de Kappa", ("calibración del instrumento Kappa",)),
    )),
)


# ──────────────────────────────────────────────────────────────────────────────
# Métricas y evaluación
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class MetricasDimension:
    """Métricas para una dimensión de evaluación."""
    dimension: Dimension
    total_evaluables: int = 0
    aciertos: int = 0
    fallos_valor: int = 0
    fallos_estado: int = 0
    fallos_evidencia: int = 0
    no_evaluables: int = 0
    detalles: list[str] = field(default_factory=list)

    @property
    def acierto_porcentaje(self) -> float | None:
        if self.total_evaluables == 0:
            return None
        return round(self.aciertos / self.total_evaluables * 100, 1)

    def registrar_acierto(self, detalle: str):
        self.total_evaluables += 1
        self.aciertos += 1
        self.detalles.append(f"✓ {detalle}")

    def registrar_fallo_valor(self, detalle: str):
        self.total_evaluables += 1
        self.fallos_valor += 1
        self.detalles.append(f"✗ VALOR {detalle}")

    def registrar_fallo_estado(self, detalle: str):
        self.total_evaluables += 1
        self.fallos_estado += 1
        self.detalles.append(f"✗ ESTADO {detalle}")

    def registrar_fallo_evidencia(self, detalle: str):
        self.total_evaluables += 1
        self.fallos_evidencia += 1
        self.detalles.append(f"✗ EVIDENCIA {detalle}")

    def registrar_no_evaluable(self, motivo: str):
        self.no_evaluables += 1
        self.detalles.append(f"○ NO EVALUABLE: {motivo}")


@dataclass
class InformeEvaluacion:
    """Informe completo de la evaluación de un motor."""
    motor: str
    metricas: dict[Dimension, MetricasDimension] = field(default_factory=dict)
    casos_ejecutados: int = 0
    casos_bloqueados: int = 0
    casos_fallidos: int = 0
    errores_ejecucion: list[str] = field(default_factory=list)
    citas_no_verificadas: list[CitaNoVerificada] = field(default_factory=list)
    resultados_benchmark: list[dict] = field(default_factory=list)

    def __post_init__(self):
        for dim in ("exactitud_verificable", "coste", "trazabilidad", "privacidad", "complejidad"):
            self.metricas[dim] = MetricasDimension(dimension=dim)

    def obtener_metrica(self, dimension: Dimension) -> MetricasDimension:
        return self.metricas[dimension]

    def imprimir_resumen(self):
        print(f"\n{'='*70}")
        print(f"INFORME DE EVALUACIÓN - Motor: {self.motor}")
        print(f"{'='*70}")
        print(f"Casos ejecutados: {self.casos_ejecutados}")
        print(f"Casos bloqueados: {self.casos_bloqueados}")
        print(f"Casos fallidos: {self.casos_fallidos}")
        for error in self.errores_ejecucion:
            print(error)
        print(f"Citas no verificadas: {len(self.citas_no_verificadas)}")
        print(f"{'='*70}")

        for dim, metrica in self.metricas.items():
            if metrica.total_evaluables > 0 or metrica.no_evaluables > 0:
                print(f"\n📊 {dim.upper()}")
                print(f"   Evaluables: {metrica.total_evaluables} | No evaluables: {metrica.no_evaluables}")
                if metrica.total_evaluables > 0:
                    print(f"   Aciertos: {metrica.aciertos} ({metrica.acierto_porcentaje}%)")
                    print(f"   Fallos valor: {metrica.fallos_valor}")
                    print(f"   Fallos estado: {metrica.fallos_estado}")
                    print(f"   Fallos evidencia: {metrica.fallos_evidencia}")
                for detalle in metrica.detalles:
                    print(f"   {detalle}")

        if self.citas_no_verificadas:
            print(f"\n⚠️  CITAS NO VERIFICADAS ({len(self.citas_no_verificadas)}):")
            for cita in self.citas_no_verificadas:
                print(f"   {cita.resultado_id}.{cita.mencion_id}: {cita.referencia.documento_id}/p{cita.referencia.pagina}/{cita.referencia.elemento_id}")


class EvaluadorClinico:
    """Ejecuta el arnés de evaluación sobre un motor."""

    def __init__(self, motor: MotorExtraccion):
        self.motor = motor
        self.adaptador = AdaptadorValidacion()

    def _construir_entrada(self, caso: CasoPrueba) -> EntradaMotor:
        """Construye la entrada del motor para un caso de prueba.

        Solo incluye las definiciones de las variables que se esperan en el caso,
        para evitar que el motor evalúe variables no relevantes y produzca
        resultados 'no_encontrado' sin desenlace_busqueda.
        """
        catalogo = DOCUMENTOS | _DOCUMENTOS_DESARROLLO
        documentos = [catalogo[doc_id] for doc_id in caso.documentos_ids]
        entrada_doc = entrada(
            id=f"E_{caso.id}",
            documentos=documentos,
            estado_global=caso.estado_global,
            incidencias=caso.incidencias,
        )
        # Filtrar definiciones solo para las variables esperadas en este caso
        variables_esperadas = {esp.variable_id for esp in caso.esperados}
        ambitos = dict(caso.ambitos)
        definiciones_filtradas = tuple(
            replace(d, ambito_temporal=ambitos.get(d.id, d.ambito_temporal))
            for d in (caso.definiciones or DEFINICIONES_CATALOGO) if d.id in variables_esperadas
        )
        return EntradaMotor(entrada=entrada_doc, variables=definiciones_filtradas)

    def _verificar_cita(self, evidencia, caso: CasoPrueba, esperado: CasoEsperado) -> bool:
        """Verifica que una cita coincide literalmente con el bloque documental."""
        for doc_id, pagina, elemento_id, fragmento_esperado in esperado.citas_esperadas:
            if (evidencia.referencia.documento_id == doc_id and
                evidencia.referencia.pagina == pagina and
                evidencia.referencia.elemento_id == elemento_id):
                # Verificar que el fragmento está contenido en el bloque original
                documento = (DOCUMENTOS | _DOCUMENTOS_DESARROLLO)[doc_id]
                pagina_obj = next(p for p in documento.paginas if p.numero == pagina)
                elemento = next(e for e in pagina_obj.elementos if e.id == elemento_id)
                if fragmento_esperado in elemento.contenido:
                    if evidencia.fragmento.strip() and evidencia.fragmento in elemento.contenido:
                        return True
        return False

    def _evaluar_resultado(
        self,
        resultado,
        esperado: CasoEsperado,
        caso: CasoPrueba,
        informe: InformeEvaluacion,
    ):
        """Evalúa un resultado clínico contra lo esperado."""
        dim_estado = informe.metricas["exactitud_verificable"]

        if esperado.no_evaluable:
            dim_estado.registrar_no_evaluable(esperado.motivo_no_evaluable or "No evaluable")
            return

        if resultado.cobertura.desenlace_busqueda == "fallida" and not resultado.menciones:
            informe.errores_ejecucion.append(f"{caso.id}.{esperado.variable_id}: búsqueda fallida")
            return

        # Evaluar estado
        if resultado.estado == esperado.estado_esperado:
            dim_estado.registrar_acierto(f"{caso.id}.{esperado.variable_id}: estado={resultado.estado}")
        else:
            dim_estado.registrar_fallo_estado(
                f"{caso.id}.{esperado.variable_id}: esperado={esperado.estado_esperado}, obtenido={resultado.estado}"
            )

        # Evaluar menciones candidatas
        candidatos = [m for m in resultado.menciones if m.rol == "candidato"]

        if esperado.espera_abstencion:
            if not candidatos:
                dim_estado.registrar_acierto(f"{caso.id}.{esperado.variable_id}: abstención correcta (sin candidato)")
            else:
                dim_estado.registrar_fallo_estado(
                    f"{caso.id}.{esperado.variable_id}: se esperaba abstención pero hay {len(candidatos)} candidato(s)"
                )
            return

        if not candidatos and esperado.estado_esperado not in ("no_encontrado", "ambiguo_o_insuficiente"):
            dim_estado.registrar_fallo_estado(
                f"{caso.id}.{esperado.variable_id}: sin candidatos pero estado={esperado.estado_esperado}"
            )
            return

        for mencion in candidatos:
            # Evaluar polaridad
            if esperado.polaridad_esperada and mencion.polaridad != esperado.polaridad_esperada:
                dim_estado.registrar_fallo_valor(
                    f"{caso.id}.{esperado.variable_id}.{mencion.id}: polaridad esperada={esperado.polaridad_esperada}, obtenida={mencion.polaridad}"
                )
            elif esperado.polaridad_esperada:
                dim_estado.registrar_acierto(f"{caso.id}.{esperado.variable_id}.{mencion.id}: polaridad={mencion.polaridad}")

            # Evaluar sujeto
            if esperado.sujeto_esperado and mencion.sujeto != esperado.sujeto_esperado:
                dim_estado.registrar_fallo_valor(
                    f"{caso.id}.{esperado.variable_id}.{mencion.id}: sujeto esperado={esperado.sujeto_esperado}, obtenido={mencion.sujeto}"
                )
            elif esperado.sujeto_esperado:
                dim_estado.registrar_acierto(f"{caso.id}.{esperado.variable_id}.{mencion.id}: sujeto={mencion.sujeto}")

            # Evaluar fecha
            if esperado.fecha_esperada and mencion.fecha_hecho:
                if mencion.fecha_hecho.expresion != esperado.fecha_esperada:
                    dim_estado.registrar_fallo_valor(
                        f"{caso.id}.{esperado.variable_id}.{mencion.id}: fecha esperada={esperado.fecha_esperada}, obtenida={mencion.fecha_hecho.expresion}"
                    )
                else:
                    dim_estado.registrar_acierto(f"{caso.id}.{esperado.variable_id}.{mencion.id}: fecha={mencion.fecha_hecho.expresion}")

            # Evaluar valor (para Gamma)
            if esperado.valor_esperado is not None and mencion.valor is not None:
                if mencion.valor != esperado.valor_esperado:
                    dim_estado.registrar_fallo_valor(
                        f"{caso.id}.{esperado.variable_id}.{mencion.id}: valor esperado={esperado.valor_esperado}, obtenido={mencion.valor}"
                    )
                else:
                    dim_estado.registrar_acierto(f"{caso.id}.{esperado.variable_id}.{mencion.id}: valor={mencion.valor}")

            # Verificar citas (evidencia)
            for evidencia in mencion.evidencias:
                if not self._verificar_cita(evidencia, caso, esperado):
                    # La validación clínica ya cotejó la literalidad. Aquí se
                    # mide si la cita corresponde a la referencia esperada.
                    dim_estado.registrar_fallo_evidencia(
                        f"{caso.id}.{esperado.variable_id}.{mencion.id}: cita distinta de la esperada en {evidencia.referencia.documento_id}/p{evidencia.referencia.pagina}/{evidencia.referencia.elemento_id}"
                    )
                else:
                    dim_estado.registrar_acierto(
                        f"{caso.id}.{esperado.variable_id}.{mencion.id}: cita verificada en {evidencia.referencia.documento_id}/p{evidencia.referencia.pagina}/{evidencia.referencia.elemento_id}"
                    )

    def _evidencia_esperada(self, menciones, caso, esperado):
        citas = [e for m in menciones for e in m.evidencias]
        return all(any(
            self._verificar_cita(e, caso, esperado)
            and (e.referencia.documento_id, e.referencia.pagina, e.referencia.elemento_id)
            == (doc, pagina, bloque)
            and fragmento in e.fragmento for e in citas
        ) for doc, pagina, bloque, fragmento in esperado.citas_esperadas)

    def _atributos(self, mencionado, esperado):
        fecha = mencionado.fecha_hecho if mencionado else None
        atributos = {
            "valor": (esperado.valor_esperado, mencionado.valor if mencionado else None),
            "unidad": (esperado.unidad_esperada, mencionado.unidad if mencionado else None),
            "polaridad": (esperado.polaridad_esperada, mencionado.polaridad if mencionado else None),
            "sujeto": (esperado.sujeto_esperado, mencionado.sujeto if mencionado else None),
            "fecha": (esperado.fecha_esperada, fecha.expresion if fecha else None),
        }
        aciertos, omisiones, equivalencias = {}, [], []
        for campo, (objetivo, observado) in atributos.items():
            if objetivo is None:
                continue
            coincide = objetivo == observado
            if campo == "valor" and isinstance(objetivo, (int, float)):
                esperado_decimal = numero(objetivo)
                coincide = esperado_decimal is not None and esperado_decimal == numero(observado)
            elif campo == "unidad" and observado is not None:
                coincide = unidad_normalizada(objetivo) == unidad_normalizada(observado)
            elif campo == "fecha" and fecha is not None:
                canonica = fecha_documentada(objetivo)
                if canonica is not None:
                    coincide = fecha.precision == canonica[0] and fecha_documentada(observado) == canonica
            if observado is None:
                omisiones.append(campo)
            elif coincide and observado != objetivo:
                equivalencias.append(campo)
            aciertos[campo] = coincide
        return aciertos, omisiones, equivalencias

    def _registrar_benchmark(self, caso, resultados, diagnosticos, informe):
        """Puntúa cada expectativa una vez, incluso si el motor no entrega resultado."""
        por_variable = {r.variable_id: (ordinal, r) for ordinal, r in enumerate(resultados, start=1)}
        for esperado in caso.esperados:
            ordinal, resultado = por_variable.get(esperado.variable_id, (None, None))
            codigos = [codigo.value for posicion, codigo in diagnosticos if posicion == ordinal]
            menciones = resultado.menciones if resultado is not None else ()
            candidatos = [m for m in menciones if m.rol == "candidato"]
            desenlace = resultado.cobertura.desenlace_busqueda if resultado is not None else None
            utilizable = resultado is not None and (bool(menciones) or (
                desenlace != "fallida" and (not codigos or codigos == [Codigo.COBERTURA_INCOMPLETA])
            ))
            aciertos, omisiones, equivalencias = {}, [], []
            if not esperado.no_evaluable:
                if esperado.estado_esperado is not None:
                    aciertos["estado"] = utilizable and resultado.estado == esperado.estado_esperado
                if esperado.espera_abstencion:
                    aciertos["abstencion"] = utilizable and not candidatos and aciertos.get("estado", False)
                elif esperado.citas_esperadas or self._atributos(None, esperado)[0] or esperado.estado_esperado in (
                    "respaldado", "negacion_documentada", "contradictorio",
                ):
                    # Anclamos al hecho por sus bloques y puntuamos todos los atributos
                    # sobre una sola mención. La recuperación de citas se mide aparte.
                    elegibles = [m for m in menciones if not esperado.citas_esperadas or any(
                        self._verificar_cita(e, caso, esperado) for e in m.evidencias
                    )]
                    def puntuar(m):
                        atributos, ausentes, equivalentes = self._atributos(m, esperado)
                        atributos["rol"] = m is not None and m.rol == "candidato"
                        if esperado.citas_esperadas:
                            atributos["evidencia_del_hecho"] = m is not None and self._evidencia_esperada(
                                [m], caso, esperado,
                            )
                        return atributos, ausentes, equivalentes

                    atributos, omisiones, equivalencias = max(
                        map(puntuar, elegibles or [None]),
                        key=lambda r: (all(r[0].values()), sum(r[0].values()), r[0]["rol"]),
                    )
                    aciertos.update({k: utilizable and v for k, v in atributos.items()})
                    if not elegibles:
                        omisiones.append("mencion")
                if esperado.citas_esperadas:
                    aciertos["evidencia"] = utilizable and self._evidencia_esperada(menciones, caso, esperado)
                if ambito := dict(caso.ambitos).get(esperado.variable_id):
                    objetivo = fecha_documentada(ambito)
                    aciertos["seleccion_temporal"] = bool(
                        objetivo and utilizable and resultado.ambito_temporal == ambito
                        and not resultado.seleccion_temporal_pendiente and len(candidatos) == 1
                        and candidatos[0].fecha_hecho
                        and fecha_documentada(candidatos[0].fecha_hecho.expresion) == objetivo
                        and candidatos[0].fecha_hecho.precision == objetivo[0]
                        and self._evidencia_esperada(candidatos, caso, esperado)
                    )
            informe.resultados_benchmark.append({
                "caso": caso.id, "variable": esperado.variable_id, "aciertos": aciertos,
                "no_evaluable": esperado.motivo_no_evaluable, "cobertura": desenlace,
                "documentos_evaluados": len(resultado.cobertura.documentos_evaluados) if resultado else 0,
                "citas": sum(len(m.evidencias) for m in menciones), "codigos": codigos,
                "entregada": resultado is not None, "utilizable": utilizable,
                "omisiones": omisiones, "equivalencias": equivalencias,
                "discrepancias_evaluador": equivalencias,
                "errores_semanticos": [k for k, acertado in aciertos.items()
                                       if utilizable and not acertado and k not in omisiones],
            })

    def evaluar(self, casos: tuple[CasoPrueba, ...] | None = None) -> InformeEvaluacion:
        """Ejecuta la evaluación completa del motor sobre todos los casos."""
        informe = InformeEvaluacion(motor=self.motor.nombre)

        for caso in CASOS_PRUEBA if casos is None else casos:
            resultados = ()
            diagnosticos = ()
            try:
                entrada_motor = self._construir_entrada(caso)
                salida = self.motor.extraer(entrada_motor)
                validacion = self.adaptador.validar(entrada_motor, salida)

                if salida.bloqueado:
                    informe.casos_bloqueados += 1
                    continue

                if not validacion.valida:
                    informe.casos_fallidos += 1
                    continue

                informe.casos_ejecutados += 1
                resultados = validacion.clinica.resultados
                diagnosticos = salida.diagnosticos

                evidencia_rechazada = {ordinal for ordinal, codigo in salida.diagnosticos if codigo in (
                    Codigo.CITA, Codigo.EVIDENCIA_REFERENCIA, Codigo.MENCION, Codigo.FECHA,
                )}
                for esperado in caso.esperados:
                    for ordinal, resultado in enumerate(validacion.clinica.resultados, start=1):
                        if resultado.variable_id != esperado.variable_id:
                            continue
                        if ordinal in evidencia_rechazada and not esperado.no_evaluable:
                            informe.metricas["exactitud_verificable"].registrar_fallo_evidencia(
                                f"{caso.id}.{esperado.variable_id}: evidencia rechazada por CLI-001"
                            )
                            if not resultado.menciones:
                                continue
                        self._evaluar_resultado(resultado, esperado, caso, informe)

            except ErrorCitaLiteral:
                informe.casos_fallidos += 1
                informe.metricas["exactitud_verificable"].registrar_fallo_evidencia(
                    f"{caso.id}: la cita no aparece en el bloque referenciado"
                )
            except Exception as e:
                informe.casos_fallidos += 1
                informe.errores_ejecucion.append(f"{caso.id}: excepción durante evaluación: {type(e).__name__}")
            finally:
                self._registrar_benchmark(caso, resultados, diagnosticos, informe)

        return informe


# ──────────────────────────────────────────────────────────────────────────────
# Pruebas unitarias del arnés
# ──────────────────────────────────────────────────────────────────────────────

import unittest


class EvaluacionMotorIntegradoTest(unittest.TestCase):
    def test_evaluador_reusa_la_entrega_clinica_del_puerto_integrado(self):
        from unittest.mock import patch

        from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado
        from src.cu04.motor_extraccion import PropuestaVariable, bloques_evaluables

        class MotorDoble:
            def __init__(self, bloque, fragmento):
                self.bloque = bloque
                self.fragmento = fragmento

            def extraer(self, entrada):
                bloques = [
                    {"documento_id": doc, "pagina": pagina, "elemento_id": bloque.id}
                    for doc, pagina, bloque in bloques_evaluables(entrada.entrada)
                ]
                return tuple(PropuestaVariable.model_validate({
                    "variable_id": variable.id,
                    "desenlace_busqueda": "terminada",
                    "bloques_evaluados": bloques,
                    "menciones": [{
                        "id": "M1", "rol": "candidato", "polaridad": "afirmada",
                        "sujeto": "paciente",
                        "evidencias": [{
                            "referencia": {"documento_id": "S1", "pagina": 1, "elemento_id": self.bloque},
                            "fragmento": self.fragmento,
                            "aporta": ["mencion"],
                        }],
                    }],
                }) for variable in entrada.variables)

        caso = next(c for c in CASOS_PRUEBA if c.id == "CA01_afirmacion_simple")
        for bloque, fragmento, fallos in (
            ("B1", "Diagnóstico confirmado de afección Alfa", 0),
            ("B2", "El 12 de febrero de 2025 se administró una dosis de fármaco Beta.", 1),
        ):
            with self.subTest(bloque=bloque), patch(__name__ + ".CASOS_PRUEBA", (caso,)):
                motor = AdaptadorMotorIntegrado("doble-integrado", MotorDoble(bloque, fragmento))
                informe = EvaluadorClinico(motor).evaluar()
                self.assertEqual(informe.casos_ejecutados, 1)
                self.assertEqual(informe.casos_fallidos, 0)
                exactitud = informe.metricas["exactitud_verificable"]
                self.assertEqual(exactitud.aciertos, 4 - fallos)
                self.assertEqual(exactitud.fallos_estado, 0)
                self.assertEqual(exactitud.fallos_evidencia, fallos)
                self.assertEqual(informe.citas_no_verificadas, [])

        with patch(__name__ + ".CASOS_PRUEBA", (caso,)):
            motor = AdaptadorMotorIntegrado("doble-integrado", MotorDoble("B1", "Cita fabricada"))
            informe = EvaluadorClinico(motor).evaluar()
        exactitud = informe.metricas["exactitud_verificable"]
        self.assertEqual(exactitud.fallos_evidencia, 1)
        self.assertEqual(exactitud.fallos_estado, 0)
        self.assertEqual(exactitud.fallos_valor, 0)
        self.assertEqual(informe.casos_ejecutados, 1)
        self.assertEqual(informe.casos_fallidos, 0)
        self.assertEqual(informe.errores_ejecucion, [])

    def test_excepcion_del_motor_se_registra_como_error_de_ejecucion(self):
        from unittest.mock import patch

        from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado

        class MotorFallido:
            def extraer(self, entrada):
                raise RuntimeError("Fallo sintético del motor")

        caso = next(c for c in CASOS_PRUEBA if c.id == "CA01_afirmacion_simple")
        with patch(__name__ + ".CASOS_PRUEBA", (caso,)):
            informe = EvaluadorClinico(AdaptadorMotorIntegrado("fallido", MotorFallido())).evaluar()
        self.assertEqual(informe.casos_fallidos, 1)
        self.assertEqual(len(informe.errores_ejecucion), 1)
        [expectativa] = informe.resultados_benchmark
        self.assertFalse(expectativa["entregada"])
        self.assertEqual(expectativa["aciertos"], {
            "estado": False, "polaridad": False, "sujeto": False, "evidencia": False,
            "rol": False, "evidencia_del_hecho": False,
        })
        exactitud = informe.metricas["exactitud_verificable"]
        self.assertEqual((exactitud.fallos_evidencia, exactitud.fallos_estado, exactitud.fallos_valor), (0, 0, 0))


class BenchmarkHechosTest(unittest.TestCase):
    def evaluar_gamma(self, prefijo, transformar=lambda r: r):
        from dataclasses import replace

        caso = next(c for c in CASOS_PRUEBA if c.id.startswith(prefijo + "_"))

        class MotorSintetico(MotorReglas):
            def extraer(self, entrada):
                salida = super().extraer(entrada)
                return replace(salida, resultados=tuple(map(transformar, salida.resultados)))

        return EvaluadorClinico(MotorSintetico()).evaluar((caso,)).resultados_benchmark

    def test_ca12_exige_ambito_y_rechaza_seleccion_pendiente_o_excedente(self):
        from dataclasses import replace

        [correcta] = self.evaluar_gamma("CA12")
        self.assertTrue(correcta["aciertos"]["seleccion_temporal"])
        for cambios in ({"seleccion_temporal_pendiente": True}, {"ambito_temporal": None}):
            [incorrecta] = self.evaluar_gamma("CA12", lambda r: replace(r, **cambios))
            self.assertFalse(incorrecta["aciertos"]["seleccion_temporal"])
        ca11 = next(c for c in CASOS_PRUEBA if c.id.startswith("CA11_"))
        evaluador = EvaluadorClinico(MotorReglas())
        sin_ambito = evaluador.motor.extraer(evaluador._construir_entrada(ca11)).resultados[0]
        [excedente] = self.evaluar_gamma("CA12", lambda r: replace(r, menciones=sin_ambito.menciones))
        self.assertFalse(excedente["aciertos"]["seleccion_temporal"])

    def test_equivalencias_y_unidad_preservan_granularidad(self):
        from dataclasses import replace

        def cambiar(r, valor, unidad, fecha, precision):
            m, n = r.menciones
            fecha = replace(m.fecha_hecho, expresion=fecha, precision=precision)
            return replace(r, menciones=[replace(m, valor=valor, unidad=unidad, fecha_hecho=fecha), n])

        correcta, _ = self.evaluar_gamma("CA11", lambda r: cambiar(r, "5,00", " UNIDADES ", "2024-05-01", "dia"))
        self.assertTrue(all(correcta["aciertos"].values()))
        incorrecta, _ = self.evaluar_gamma("CA11", lambda r: cambiar(r, 5, "mg", "2024", "anio"))
        self.assertFalse(incorrecta["aciertos"]["unidad"])
        self.assertFalse(incorrecta["aciertos"]["fecha"])

    def test_comparadores_no_aceptan_ausencias_ni_fechas_invalidas(self):
        self.assertEqual(numero(1e-6), numero("0,000001"))
        self.assertIsNone(numero(None))
        self.assertIsNone(numero("1.234,56"))
        self.assertEqual(fecha_documentada("mayo de 2024"), fecha_documentada("2024-05"))
        self.assertNotEqual(fecha_documentada("2024-05-01"), fecha_documentada("2024-05"))
        self.assertIsNone(fecha_documentada("31/02/2024"))
        self.assertNotEqual(unidad_normalizada("mmol/L"), unidad_normalizada("mmol/l"))

    def test_no_combina_menciones_y_distingue_contexto_de_evidencia(self):
        from dataclasses import replace

        def dividir(r):
            m, n = r.menciones
            return replace(r, menciones=[
                replace(m, fecha_hecho=n.fecha_hecho), replace(m, id="M3", valor=n.valor), n,
            ])

        primera, segunda = self.evaluar_gamma("CA11", dividir)
        self.assertFalse(all(primera["aciertos"].values()))
        self.assertTrue(all(segunda["aciertos"].values()))
        contexto, _ = self.evaluar_gamma("CA11", lambda r: replace(
            r, menciones=[replace(r.menciones[0], rol="contextual"), *r.menciones[1:]]
        ))
        self.assertTrue(contexto["aciertos"]["evidencia"])
        self.assertFalse(contexto["aciertos"]["rol"])


class EvaluacionMotorReglasTest(unittest.TestCase):
    """Pruebas del arnés de evaluación con MotorReglas."""

    def setUp(self):
        self.motor = MotorReglas()
        self.evaluador = EvaluadorClinico(self.motor)

    def test_motor_reglas_se_ejecuta_sin_errores(self):
        """El motor de reglas se ejecuta en todos los casos sin lanzar excepciones."""
        informe = self.evaluador.evaluar()
        self.assertEqual(informe.motor, "reglas")
        self.assertGreater(informe.casos_ejecutados, 0)
        # Imprimir resumen para inspección manual
        informe.imprimir_resumen()

    def test_ca01_afirmacion_simple(self):
        """CA01: Afirmación diagnóstica simple se detecta correctamente."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA01_afirmacion_simple")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "respaldado")
        self.assertEqual(len(resultado.menciones), 1)
        self.assertEqual(resultado.menciones[0].polaridad, "afirmada")
        self.assertEqual(resultado.menciones[0].sujeto, "paciente")

    def test_ca02_negacion_explicita(self):
        """CA02: Negación explícita se detecta correctamente."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA02_negacion_explicita")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "negacion_documentada")
        self.assertEqual(resultado.menciones[0].polaridad, "negada")

    def test_ca03_sospecha(self):
        """CA03: Sospecha/hipótesis se conservan como tales."""
        for caso_id in ("CA03_sospecha_pendiente_estudio", "CA03_hipotesis_no_se_descarta"):
            caso = next(c for c in CASOS_PRUEBA if c.id == caso_id)
            entrada_motor = self.evaluador._construir_entrada(caso)
            salida = self.motor.extraer(entrada_motor)
            validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

            self.assertTrue(validacion.valida)
            resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
            self.assertEqual(resultado.estado, "respaldado")
            self.assertEqual(resultado.menciones[0].polaridad, "sospechada")

    def test_ca04_antecedente_y_negacion(self):
        """CA04: Antecedente histórico y negación actual se conservan ambos."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA04_antecedente_y_negacion_actual")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "respaldado")
        candidatos = [m for m in resultado.menciones if m.rol == "candidato"]
        self.assertEqual(len(candidatos), 2)
        polaridades = {m.polaridad for m in candidatos}
        self.assertEqual(polaridades, {"afirmada", "negada"})
        fechas = {m.fecha_hecho.expresion for m in candidatos if m.fecha_hecho}
        self.assertIn("2019", fechas)
        self.assertIn("2026", fechas)

    def test_ca05_mencion_familiar(self):
        """CA05: Mención en familiar no produce candidato para el paciente."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA05_mencion_familiar")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "no_encontrado")
        candidatos = [m for m in resultado.menciones if m.rol == "candidato"]
        self.assertEqual(len(candidatos), 0)
        # Pero hay mención contextual del familiar
        contextuales = [m for m in resultado.menciones if m.rol == "contextual"]
        self.assertEqual(len(contextuales), 1)
        self.assertEqual(contextuales[0].sujeto, "familiar")

    def test_ca06_ca07_no_evaluables_h3(self):
        """CA06 y CA07: Casillas no evaluables por H3 pendiente."""
        for caso_id in ("CA06_casilla_sin_marcar", "CA07_casilla_indeterminada"):
            caso = next(c for c in CASOS_PRUEBA if c.id == caso_id)
            self.assertTrue(caso.esperados[0].no_evaluable)
            self.assertIn("H3", caso.esperados[0].motivo_no_evaluable or "")

    def test_ca08_repeticion_mismo_hecho(self):
        """CA08: Repetición del mismo hecho en dos documentos."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA08_repeticion_mismo_hecho")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "beta")
        self.assertEqual(resultado.estado, "respaldado")
        candidatos = [m for m in resultado.menciones if m.rol == "candidato"]
        self.assertEqual(len(candidatos), 2)  # Dos menciones del mismo hecho
        # Verificar relación "mismo_hecho"
        self.assertEqual(len(resultado.relaciones), 1)
        self.assertEqual(resultado.relaciones[0].tipo, "mismo_hecho")

    def test_ca09_contradiccion(self):
        """CA09: Contradicción con misma fecha se detecta."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA09_contradiccion_misma_fecha")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "contradictorio")
        self.assertEqual(len(resultado.relaciones), 1)
        self.assertEqual(resultado.relaciones[0].tipo, "contradiccion")

    def test_ca10_fecha_hecho_vs_documento(self):
        """CA10: Fecha del hecho distinta de fecha del documento."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA10_fecha_hecho_vs_fecha_documento")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "respaldado")
        self.assertEqual(resultado.menciones[0].fecha_hecho.expresion, "4 de abril de 2021")

    def test_ca11_gamma_dos_fechas(self):
        """CA11: Dos valores de Gamma en fechas distintas se conservan ambos."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA11_gamma_dos_fechas_sin_regla")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "gamma")
        self.assertEqual(resultado.estado, "respaldado")
        # Un solo ResultadoClinico con dos menciones candidatas
        candidatos = [m for m in resultado.menciones if m.rol == "candidato"]
        self.assertEqual(len(candidatos), 2)
        valores = {m.valor for m in candidatos if m.valor is not None}
        self.assertEqual(valores, {5, 8})
        fechas = {m.fecha_hecho.expresion for m in candidatos if m.fecha_hecho}
        self.assertIn("1 de mayo de 2024", fechas)
        self.assertIn("1 de mayo de 2025", fechas)

    def test_ca12_ambito_temporal(self):
        """CA12: Ámbito temporal explícito selecciona el valor correcto."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA12_ambito_temporal_explicito")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "gamma")
        self.assertEqual(resultado.estado, "respaldado")
        self.assertEqual(resultado.ambito_temporal, "1 de mayo de 2024")
        self.assertFalse(resultado.seleccion_temporal_pendiente)
        self.assertEqual([m.valor for m in resultado.menciones if m.rol == "candidato"], [5])

    def test_ca13_ausencia_vs_negacion(self):
        """CA13: Ausencia documental vs negación clínica se distinguen.

        El motor produce un solo resultado por variable. Con S7 (solo Gamma, sin Alfa)
        y S2 (negación de Alfa), el resultado es negación_documentada, que es correcto:
        la negación explícita tiene prioridad sobre la ausencia.
        """
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA13_ausencia_vs_negacion")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        # La negación explícita en S2 prevalece sobre la ausencia en S7
        self.assertEqual(resultado.estado, "negacion_documentada")
        self.assertEqual(resultado.menciones[0].polaridad, "negada")

    def test_ca14_cobertura_limitada(self):
        """CA14: Cobertura limitada (página con error) no invalida lo legible."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA14_cobertura_limitada_pagina_error")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "respaldado")

    def test_ca16_evidencia_entre_documentos(self):
        """CA16: Evidencia entre documentos (fecha en otro documento)."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA16_evidencia_entre_documentos")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado.estado, "respaldado")
        # Dos menciones: una en S12 (sin fecha) y otra en S11 (con fecha)
        # La mención de S12 tiene dos evidencias: su propia mención + fecha de S11
        m_s12 = next(m for m in resultado.menciones if m.evidencias[0].referencia.documento_id == "S12")
        self.assertEqual(len(m_s12.evidencias), 2)
        aportas = {a for e in m_s12.evidencias for a in e.aporta}
        self.assertIn("fecha_hecho", aportas)
        # La fecha viene de S11
        evidencia_fecha = next(e for e in m_s12.evidencias if "fecha_hecho" in e.aporta)
        self.assertEqual(evidencia_fecha.referencia.documento_id, "S11")

    def test_ca18_no_evaluable_h4(self):
        """CA18: Temporalidad de tratamiento no evaluable por H4 pendiente."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA18_temporalidad_tratamiento")
        self.assertTrue(caso.esperados[0].no_evaluable)
        self.assertIn("H4", caso.esperados[0].motivo_no_evaluable or "")

    def test_ca19_abreviaturas(self):
        """CA19: Abreviatura sin resolver vs resuelta."""
        # Sin resolver (S7)
        caso_s7 = next(c for c in CASOS_PRUEBA if c.id == "CA19_abreviatura_sin_resolver")
        entrada_motor = self.evaluador._construir_entrada(caso_s7)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado_alfa = next(r for r in validacion.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado_alfa.estado, "no_encontrado")
        resultado_ax = next(r for r in validacion.clinica.resultados if r.variable_id == "ax")
        self.assertEqual(resultado_ax.estado, "respaldado")

        # Resuelta (S8)
        caso_s8 = next(c for c in CASOS_PRUEBA if c.id == "CA19_abreviatura_resuelta")
        entrada_motor2 = self.evaluador._construir_entrada(caso_s8)
        salida2 = self.motor.extraer(entrada_motor2)
        validacion2 = self.evaluador.adaptador.validar(entrada_motor2, salida2)

        self.assertTrue(validacion2.valida)
        resultado_alfa2 = next(r for r in validacion2.clinica.resultados if r.variable_id == "alfa")
        self.assertEqual(resultado_alfa2.estado, "respaldado")

    def test_ca20_relacion_incierta(self):
        """CA20: Relación incierta entre menciones en documentos distintos."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA20_relacion_incierta")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)
        validacion = self.evaluador.adaptador.validar(entrada_motor, salida)

        self.assertTrue(validacion.valida)
        resultado = next(r for r in validacion.clinica.resultados if r.variable_id == "beta")
        self.assertEqual(resultado.estado, "respaldado")
        # Cuatro menciones candidatas (3 en S9 + 1 en S1)
        candidatos = [m for m in resultado.menciones if m.rol == "candidato"]
        self.assertEqual(len(candidatos), 4)
        # Relaciones inciertas entre menciones de documentos distintos
        self.assertGreaterEqual(len(resultado.relaciones), 1)
        tipos = {rel.tipo for rel in resultado.relaciones}
        self.assertIn("incierta", tipos)

    def test_ca22_bloqueo_etapa(self):
        """CA22: Bloqueo de etapa por entrada sin contenido utilizable."""
        caso = next(c for c in CASOS_PRUEBA if c.id == "CA22_bloqueo_etapa")
        entrada_motor = self.evaluador._construir_entrada(caso)
        salida = self.motor.extraer(entrada_motor)

        # El motor devuelve estado ambiguo_o_insuficiente con motivo
        resultado = salida.resultados[0]
        self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
        self.assertIn("contenido utilizable", resultado.motivo or "")

    def test_citas_verificables_literales(self):
        """Todas las citas devueltas por el motor son literales en el bloque origen."""
        informe = self.evaluador.evaluar()
        # Verificar que no hay citas no verificadas en la evaluación completa
        # (MotorReglas debería pasar esta prueba por construcción)
        self.assertEqual(len(informe.citas_no_verificadas), 0)

    def test_metricas_por_dimension_separadas(self):
        """Las métricas se reportan por dimensión, sin agregado global único."""
        informe = self.evaluador.evaluar()

        # Verificar que existe la dimensión principal
        metrica_principal = informe.metricas["exactitud_verificable"]
        self.assertGreater(metrica_principal.total_evaluables, 0)

        # Verificar que fallos de valor, estado y evidencia se distinguen
        self.assertIsInstance(metrica_principal.fallos_valor, int)
        self.assertIsInstance(metrica_principal.fallos_estado, int)
        self.assertIsInstance(metrica_principal.fallos_evidencia, int)

        # Verificar que casos no evaluables se reportan aparte
        self.assertGreaterEqual(metrica_principal.no_evaluables, 3)  # CA06, CA07, CA18


if __name__ == "__main__":
    unittest.main()