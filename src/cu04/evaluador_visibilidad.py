"""Evaluador trivaluado de condiciones de visibilidad e incorporación (R1–R11).

Implementa la evaluación de expresiones del libro de códigos REDCap con lógica de tres valores:
- cumplida: la condición se verifica como verdadera
- incumplida: la condición se verifica como falsa
- no_evaluable: no hay información suficiente para determinar el resultado

Maneja correctamente:
- Conjunciones (AND): una parte falsa → incumplida aunque otra sea desconocida
- Campos checkbox: opción marcada no descarta otras no mencionadas
- Separación visibilidad/incorporación: visibilidad cumplida ≠ incorporación automática
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from enum import Enum
from operator import eq, ge, gt, le, lt, ne
from typing import Any


class EstadoEvaluacion(str, Enum):
    """Estados posibles de la evaluación trivaluada."""
    CUMPLIDA = "cumplida"
    INCUMPLEIDA = "incumplida"
    NO_EVALUABLE = "no_evaluable"


@dataclass(frozen=True)
class ResultadoEvaluacion:
    """Resultado de evaluar una condición."""
    estado: EstadoEvaluacion
    """Estado de la evaluación: cumplida, incumplida o no_evaluable."""
    valores_usados: dict[str, Any]
    """Valores o estados usados para evaluar la condición."""
    motivo: str
    """Motivo o explicación del resultado."""
    expresion_original: str
    """Expresión original evaluada."""


@dataclass(frozen=True)
class ValorCampo:
    """Representa el valor conocido de un campo para evaluación."""
    campo_id: str
    """Identificador del campo (ej: 'tipo_de_tratamiento1')."""
    tipo: str
    """Tipo del campo: 'checkbox', 'dropdown', 'radio', 'yesno', 'text', 'number', 'date_dmy'."""
    valor: Any
    """Valor conocido del campo. Para checkbox: dict[codigo] -> bool|None (True=marcada, False=no marcada, None=indeterminada)."""
    opciones: dict[str, str] | None = None
    """Opciones del campo (código -> etiqueta) para checkbox/dropdown/radio."""
    evidencia: str | None = None
    """Referencia a la evidencia que sustenta este valor."""


class ErrorEvaluacion(Exception):
    """Error durante la evaluación de una condición."""
    def __init__(self, mensaje: str, expresion: str | None = None):
        self.expresion = expresion
        super().__init__(mensaje)


# Gramática de preparación 2.0. Una ampliación que cambie sus trazas requiere otro evaluador.
PATRON_ID_CAMPO = re.compile(r"[a-zA-Z0-9_]+")
PATRON_CASILLA = re.compile(rf"""\[({PATRON_ID_CAMPO.pattern})\((-?[0-9]+)\)\]\s*=\s*(['"])([01])\3""")
PATRON_CAMPO_SIMPLE = re.compile(rf"""\[({PATRON_ID_CAMPO.pattern})\]\s*(!=|=)\s*(['"])([^'"]*)\3""")
PATRON_COMPARACION_NUMERICA = re.compile(rf"""\[({PATRON_ID_CAMPO.pattern})\]\s*(>=|<=|>|<)\s*(['"])([^'"]*)\3""")
PATRON_LITERAL_O_AND = re.compile(r"""'[^']*'|"[^"]*"|\s+and\s+""", re.IGNORECASE)
PATRON_NUMERO = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
OPERADORES_NUMERICOS = {">=": ge, "<=": le, ">": gt, "<": lt, "=": eq, "!=": ne}


def parsear_expresion(expresion: str) -> list[str]:
    """Divide una expresión en sus partes conectadas por AND.
    
    Args:
        expresion: Expresión REDCap como "[campo(2)] = '1' and [otro] >= '2'"
        
    Returns:
        Lista de sub-expresiones individuales.
    """
    partes = []
    inicio = 0
    for token in PATRON_LITERAL_O_AND.finditer(expresion):
        if token.group().strip().casefold() == "and":
            partes.append(expresion[inicio:token.start()].strip())
            inicio = token.end()
    return [*partes, expresion[inicio:].strip()]


def parsear_condicion_simple(condicion: str) -> tuple[str, str, str, str, str | None]:
    """Parsea una condición simple y devuelve sus componentes.
    
    Returns:
        Tupla (tipo_condicion, campo_id, operador, valor_esperado, codigo_casilla_opcional)
        tipo_condicion: 'casilla', 'comparacion', 'igualdad'
    """
    # Casilla de checkbox: [campo(codigo)] = '1' o '0'
    match = PATRON_CASILLA.fullmatch(condicion)
    if match:
        campo_id, codigo, _, valor = match.groups()
        return 'casilla', campo_id, '=', valor, codigo
    
    # Comparación numérica: [campo] >= '2'
    match = PATRON_COMPARACION_NUMERICA.fullmatch(condicion)
    if match:
        campo_id, operador, _, valor = match.groups()
        try:
            _decimal_finito(valor)
        except ValueError:
            raise ErrorEvaluacion("El umbral de comparación no es numérico y finito") from None
        return 'comparacion', campo_id, operador, valor, None
    
    # Igualdad simple: [campo] = 'valor'
    match = PATRON_CAMPO_SIMPLE.fullmatch(condicion)
    if match:
        campo_id, operador, _, valor = match.groups()
        return 'igualdad', campo_id, operador, valor, None
    
    raise ErrorEvaluacion("La expresión contiene una condición o sintaxis no soportada")


def _decimal_finito(valor: Any) -> Decimal:
    literal = str(valor)
    if not PATRON_NUMERO.fullmatch(literal):
        raise ValueError("Se requiere una representación numérica admitida")
    try:
        numero = Decimal(literal)
    except InvalidOperation:
        raise ValueError("Se requiere un número") from None
    if not numero.is_finite():
        raise ValueError("Se requiere un número finito")
    return numero


def obtener_valor_campo(valores: dict[str, ValorCampo], campo_id: str) -> ValorCampo | None:
    """Obtiene el valor conocido de un campo."""
    return valores.get(campo_id)


def evaluar_casilla(valor_campo: ValorCampo | None, codigo_casilla: str, valor_esperado: str) -> ResultadoEvaluacion:
    """Evalúa una condición de casilla de checkbox: [campo(codigo)] = '1'/'0'.
    
    Lógica trivaluada para checkbox:
    - Si la casilla está marcada (True) y se espera '1' → cumplida
    - Si la casilla está marcada (True) y se espera '0' → incumplida
    - Si la casilla NO está marcada (False) y se espera '0' → cumplida
    - Si la casilla NO está marcada (False) y se espera '1' → incumplida
    - Si la casilla es indeterminada (None/no mencionada) → no_evaluable
    """
    expresion = f"[{valor_campo.campo_id}({codigo_casilla})] = '{valor_esperado}'" if valor_campo else f"[campo_desconocido({codigo_casilla})] = '{valor_esperado}'"
    
    if valor_campo is None:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={},
            motivo=f"Campo no disponible para evaluar la casilla {codigo_casilla}",
            expresion_original=expresion,
        )
    
    if valor_campo.tipo != 'checkbox':
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'tipo': valor_campo.tipo},
            motivo=f"Campo '{valor_campo.campo_id}' no es de tipo checkbox (es {valor_campo.tipo})",
            expresion_original=expresion,
        )
    
    # Para checkbox, el valor es un dict[codigo] -> bool|None
    casillas = valor_campo.valor if isinstance(valor_campo.valor, dict) else {}
    estado_casilla = casillas.get(codigo_casilla)
    
    if estado_casilla is None:
        # Casilla no mencionada = indeterminada (no se puede afirmar ni negar)
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'casilla': codigo_casilla, 'estado': 'indeterminada'},
            motivo=f"Casilla {codigo_casilla} de '{valor_campo.campo_id}' no mencionada (indeterminada)",
            expresion_original=expresion,
        )
    
    # estado_casilla es True (marcada) o False (no marcada)
    esperado = valor_esperado == '1'
    cumplida = estado_casilla == esperado
    
    return ResultadoEvaluacion(
        estado=EstadoEvaluacion.CUMPLIDA if cumplida else EstadoEvaluacion.INCUMPLEIDA,
        valores_usados={
            'campo': valor_campo.campo_id,
            'casilla': codigo_casilla,
            'estado_casilla': 'marcada' if estado_casilla else 'no_marcada',
            'esperado': 'marcada' if esperado else 'no_marcada',
        },
        motivo=f"Casilla {codigo_casilla} de '{valor_campo.campo_id}' {'marcada' if estado_casilla else 'no marcada'} {'coincide' if cumplida else 'no coincide'} con lo esperado",
        expresion_original=expresion,
    )


def evaluar_comparacion(valor_campo: ValorCampo | None, operador: str, valor_esperado: str) -> ResultadoEvaluacion:
    """Evalúa una comparación numérica: [campo] >= '2', [campo] < '5', etc."""
    expresion = f"[{valor_campo.campo_id if valor_campo else 'campo_desconocido'}] {operador} '{valor_esperado}'"
    
    if valor_campo is None:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={},
            motivo=f"Campo no disponible para comparar",
            expresion_original=expresion,
        )
    
    # Intentar convertir a número
    try:
        valor_actual = _decimal_finito(valor_campo.valor) if valor_campo.valor is not None else None
        valor_esperado_num = _decimal_finito(valor_esperado)
    except ValueError:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'valor_actual': valor_campo.valor, 'valor_esperado': valor_esperado},
            motivo=f"Valores no numéricos para comparación: actual={valor_campo.valor}, esperado={valor_esperado}",
            expresion_original=expresion,
        )
    
    if valor_actual is None:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'valor_actual': None, 'valor_esperado': valor_esperado},
            motivo=f"Campo '{valor_campo.campo_id}' sin valor numérico",
            expresion_original=expresion,
        )
    
    # Evaluar comparación
    comparar = OPERADORES_NUMERICOS.get(operador)
    if comparar is None:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'operador': operador},
            motivo=f"Operador no soportado: {operador}",
            expresion_original=expresion,
        )
    cumplida = comparar(valor_actual, valor_esperado_num)

    return ResultadoEvaluacion(
        estado=EstadoEvaluacion.CUMPLIDA if cumplida else EstadoEvaluacion.INCUMPLEIDA,
        valores_usados={
            'campo': valor_campo.campo_id,
            'valor_actual': valor_campo.valor,
            'valor_esperado': valor_esperado,
            'operador': operador,
        },
        motivo=f"{valor_actual} {operador} {valor_esperado_num} es {'verdadero' if cumplida else 'falso'}",
        expresion_original=expresion,
    )


def evaluar_igualdad(valor_campo: ValorCampo | None, operador: str, valor_esperado: str) -> ResultadoEvaluacion:
    """Evalúa una igualdad simple: [campo] = 'valor' o [campo] != 'valor'."""
    expresion = f"[{valor_campo.campo_id if valor_campo else 'campo_desconocido'}] {operador} '{valor_esperado}'"
    
    if valor_campo is None:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={},
            motivo=f"Campo no disponible para comparar",
            expresion_original=expresion,
        )
    
    valor_actual = str(valor_campo.valor) if valor_campo.valor is not None else None
    
    if valor_actual is None:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'valor_actual': None, 'valor_esperado': valor_esperado},
            motivo=f"Campo '{valor_campo.campo_id}' sin valor",
            expresion_original=expresion,
        )
    
    if operador == '=':
        cumplida = valor_actual == valor_esperado
    elif operador == '!=':
        cumplida = valor_actual != valor_esperado
    else:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'campo': valor_campo.campo_id, 'operador': operador},
            motivo=f"Operador no soportado para igualdad: {operador}",
            expresion_original=expresion,
        )
    
    return ResultadoEvaluacion(
        estado=EstadoEvaluacion.CUMPLIDA if cumplida else EstadoEvaluacion.INCUMPLEIDA,
        valores_usados={
            'campo': valor_campo.campo_id,
            'valor_actual': valor_actual,
            'valor_esperado': valor_esperado,
            'operador': operador,
        },
        motivo=f"'{valor_actual}' {operador} '{valor_esperado}' es {'verdadero' if cumplida else 'falso'}",
        expresion_original=expresion,
    )


def evaluar_condicion_simple(condicion: str, valores: dict[str, ValorCampo]) -> ResultadoEvaluacion:
    """Evalúa una condición simple (sin AND)."""
    tipo, campo_id, operador, valor_esperado, codigo_casilla = parsear_condicion_simple(condicion)
    valor_campo = obtener_valor_campo(valores, campo_id)
    if valor_campo is None:
        traza = {"campo": campo_id, "valor_actual": None}
        if codigo_casilla is not None:
            traza["casilla"] = codigo_casilla
        return ResultadoEvaluacion(EstadoEvaluacion.NO_EVALUABLE, traza,
                                    f"Campo '{campo_id}' no disponible", condicion)
    if (valor_campo.tipo == "checkbox") != (tipo == "casilla"):
        raise ErrorEvaluacion("Una referencia a checkbox requiere el tipo y el código de opción correspondientes")

    if tipo == 'casilla':
        return evaluar_casilla(valor_campo, codigo_casilla, valor_esperado)
    elif tipo == 'igualdad' and valor_campo.tipo == 'number':
        try:
            _decimal_finito(valor_esperado)
        except ValueError:
            raise ErrorEvaluacion("El operando de igualdad numérica no es numérico y finito") from None
        return evaluar_comparacion(valor_campo, operador, valor_esperado)
    elif tipo == 'comparacion':
        return evaluar_comparacion(valor_campo, operador, valor_esperado)
    elif tipo == 'igualdad':
        return evaluar_igualdad(valor_campo, operador, valor_esperado)
    else:
        raise ErrorEvaluacion(f"Tipo de condición desconocido: {tipo}", condicion)


def evaluar_expresion_completa(expresion: str, valores: dict[str, ValorCampo]) -> ResultadoEvaluacion:
    """Evalúa una expresión completa con posibles AND.
    
    Lógica trivaluada para AND:
    - Si alguna parte es INCUMPLEIDA → toda la expresión es INCUMPLEIDA (cortocircuito)
    - Si todas las partes son CUMPLIDA → CUMPLIDA
    - Si alguna parte es NO_EVALUABLE y ninguna es INCUMPLEIDA → NO_EVALUABLE
    """
    partes = parsear_expresion(expresion)
    
    if not expresion.strip():
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={},
            motivo="Expresión vacía",
            expresion_original=expresion,
        )
    
    if len(partes) == 1:
        return replace(evaluar_condicion_simple(partes[0], valores), expresion_original=expresion)
    
    # Evaluar cada parte
    resultados_partes = [evaluar_condicion_simple(parte, valores) for parte in partes]
    
    # Verificar si alguna es incumplida (cortocircuito AND)
    for resultado in resultados_partes:
        if resultado.estado == EstadoEvaluacion.INCUMPLEIDA:
            return ResultadoEvaluacion(
                estado=EstadoEvaluacion.INCUMPLEIDA,
                valores_usados={
                    'partes': [r.valores_usados for r in resultados_partes],
                    'parte_falsa': resultado.expresion_original,
                },
                motivo=f"Conjunción falsa por: {resultado.motivo}",
                expresion_original=expresion,
            )
    
    # Verificar si todas son cumplidas
    if all(r.estado == EstadoEvaluacion.CUMPLIDA for r in resultados_partes):
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.CUMPLIDA,
            valores_usados={'partes': [r.valores_usados for r in resultados_partes]},
            motivo="Todas las partes de la conjunción se cumplen",
            expresion_original=expresion,
        )
    
    # Hay al menos una no_evaluable y ninguna incumplida
    no_evaluables = [r for r in resultados_partes if r.estado == EstadoEvaluacion.NO_EVALUABLE]
    return ResultadoEvaluacion(
        estado=EstadoEvaluacion.NO_EVALUABLE,
        valores_usados={'partes': [r.valores_usados for r in resultados_partes]},
        motivo=f"Partes no evaluables: {', '.join(r.expresion_original for r in no_evaluables)}",
        expresion_original=expresion,
    )


def evaluar_condicion_v2_0(expresion: str, valores: dict[str, ValorCampo]) -> ResultadoEvaluacion:
    """Evalúa con la gramática y traza fijadas por el contrato de preparación 2.0."""
    try:
        return evaluar_expresion_completa(expresion, valores)
    except ErrorEvaluacion as e:
        return ResultadoEvaluacion(
            estado=EstadoEvaluacion.NO_EVALUABLE,
            valores_usados={'error': str(e), 'expresion': e.expresion},
            motivo=f"Error al parsear/evaluar: {e}",
            expresion_original=expresion or "",
        )


def evaluar_visibilidad(expresion: str, valores: dict[str, ValorCampo]) -> ResultadoEvaluacion:
    """Evalúa una condición de visibilidad (R1–R11)."""
    return evaluar_condicion_v2_0(expresion, valores)


def evaluar_regla_incorporacion_v2_0(regla_incorporacion: str | None,
                                    valores: dict[str, ValorCampo]) -> ResultadoEvaluacion:
    if regla_incorporacion is None:
        return ResultadoEvaluacion(
            EstadoEvaluacion.NO_EVALUABLE, {}, "Falta regla de incorporación explícita", "",
        )
    resultado = evaluar_condicion_v2_0(regla_incorporacion, valores)
    return replace(resultado, motivo=f"Regla de incorporación {resultado.estado.value}. {resultado.motivo}")


def evaluar_incorporacion(expresion_visibilidad: str, valores: dict[str, ValorCampo],
                          regla_incorporacion: str | None = None) -> ResultadoEvaluacion:
    """Firma de #31. La visibilidad carece de efecto sobre esta evaluación."""
    return evaluar_regla_incorporacion_v2_0(regla_incorporacion, valores)


# Expresiones R1-R11 del libro de códigos (para referencia)
EXPRESIONES_R = {
    'R1': "[entrada_por_proyecto_de_in] = '1'",
    'R2': "[mutaci_n_germinal_identifi] = '1'",
    'R3': "[tipo_de_tratamiento1(2)] = '1'",
    'R4': "[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '1'",
    'R5': "[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '2'",
    'R6': "[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '3'",
    'R7': "[quimioterapia_completada] = '0'",
    'R8': "[motivo_fin_quimioterapia] = '777'",
    'R9': "[reducci_n_dosis] = '1'",
    'R10': "[aumento_dosis] = '1'",
    'R11': "[retraso_en_la_dosis] = '1'",
}


def evaluar_condicion_r(
    ref: str,
    valores: dict[str, ValorCampo],
    regla_incorporacion: str | None = None
) -> tuple[ResultadoEvaluacion, ResultadoEvaluacion]:
    """Evalúa una condición R (R1-R11) devolviendo visibilidad e incorporación por separado.
    
    Args:
        ref: Referencia como 'R1', 'R2', ..., 'R11'
        valores: Valores conocidos de los campos
        regla_incorporacion: Regla adicional de incorporación (opcional)
        
    Returns:
        Tupla (resultado_visibilidad, resultado_incorporacion)
    """
    expresion = EXPRESIONES_R.get(ref.upper())
    if not expresion:
        raise ErrorEvaluacion(f"Referencia R desconocida: {ref}")
    
    visibilidad = evaluar_visibilidad(expresion, valores)
    incorporacion = evaluar_incorporacion(expresion, valores, regla_incorporacion)
    
    return visibilidad, incorporacion
