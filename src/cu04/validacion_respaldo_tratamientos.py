"""Respaldo de propuestas explícitas en las definiciones experimentales de #116."""

import re
from datetime import date

from .config import normalizar_etiqueta
from .contracts.clinico import Evidencia, Mencion
from .contracts.documental import CitaPropuestaTexto
from .contracts.preparacion import fecha_dmy
from .motor_extraccion import Definicion, PropuestaVariable
from .validacion_propuesta import clave_bloque

_REFERENCIAS_LINEA = {
    **{f"cu04/102/v1/{fila}/definicion": (1, hecho)
       for fila, hecho in enumerate(("esquema", "ciclos", "inicio", "progresion"), 363)},
    "issue-17/seguimiento-primera-linea-explicito": (1, "seguimiento"),
    **{f"cu04/103/fila-{fila}/definicion": (ordinal, hecho)
       for ordinal, primera_fila in ((2, 369), (3, 375))
       for fila, hecho in enumerate(("esquema", "ciclos", "inicio", "progresion", "seguimiento"), primera_fila)},
}
_IDS_LINEA = {
    "esquema": "linea_qt", "ciclos": "ciclos_qt", "inicio": "inicio_qt_linea",
    "progresion": "fecha_progresion_linea", "seguimiento": "fecha_ultimo_seguimiento_l",
}
_DPYD = ("fenotipo_dpyd", "cu04/105/fila-459/definicion")
_FIN = ("quimioterapia_completada", "cu04/104/391/definicion")

_DMY = r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}"
_ISO = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
          "agosto", "septiembre", "octubre", "noviembre", "diciembre")
_FECHA_NATURAL = rf"([0-9]{{1,2}}) de ({'|'.join(_MESES)}) de ([0-9]{{4}})"
_FECHA = rf"(?:{_DMY}|{_ISO}|{_FECHA_NATURAL})"

# El contenido libre de un esquema o fenotipo debe ser un valor inequívoco.
_VALOR_DUDOSO = re.compile(
    r"[,;:!?()]|\b(?:o|u|vs|versus|no|posible|probable|pendiente|"
    r"sospech(?:a|ado)|descartad[oa]|familiar|ajeno|"
    r"(?:previst|programad|planificad|prescrit)[oa]s?|programar|planificar|prescribir)\b"
    r"|\b(?:de|para|en) (?:(?:su|sus|la|el|un|una) )?"
    r"(?:madre|padre|herman[oa]s?|hij[oa]s?|cónyuge|pareja|otra persona|otr[oa] paciente)\b"
)
_FENOTIPO_DUDOSO = re.compile(
    r"/|\b(?:y|e|inferid[oa]|deducid[oa]|estimad[oa]|predich[oa]|presunt[oa])\b"
)

_CURSO = r"(?:el )?curso(?: (?:previsto|de quimioterapia|del episodio(?: índice)?|de este episodio)){0,2}"
_CANTIDAD = (
    r"(?:[1-9][0-9]*|un(?:o)?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|"
    r"trece|catorce|quince|dieci(?:séis|siete|ocho|nueve)|veinte|"
    r"veinti(?:ún|uno|dós|trés|cuatro|cinco|séis|siete|ocho|nueve))"
)
_FIN_CAUSA = r"(?: por (?:toxicidad|traslado|exitus))?"
_FIN_FRASE = re.compile(r"(?<=[.!?])\s+")
_CIERRE_COMPLETO = rf"(?:el paciente )?completó (?:todo )?(?:la quimioterapia|{_CURSO})"
_CIERRE_INCOMPLETO = (
    rf"{_CURSO} terminó definitivamente sin completarse",
    r"finalizó (?:la )?quimioterapia sin completar el curso",
    r"(?:el )?fin definitivo sin completar la quimioterapia" + _FIN_CAUSA,
    r"se suspendió definitivamente (?:el curso de|la) quimioterapia sin completar(?:lo|la)" + _FIN_CAUSA,
    r"quimioterapia no completada por toxicidad",
    r"no completó la quimioterapia debido al exitus",
)
_ENCABEZADO_EPISODIO = r"(?:paciente [\w -]+, tumor [\w -]+, episodio [\w -]+: )?"


def _texto(texto: str) -> str:
    return normalizar_etiqueta(" ".join(texto.split())).rstrip(".")


def _pasajes(fragmento: str, bloque: str, referencia=None):
    """Recupera cada frase que contiene la cita, incluida su continuación."""
    separador = _FIN_FRASE
    if isinstance(referencia, CitaPropuestaTexto):
        limites = [(referencia.inicio, referencia.fin)]
        separador = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
    else:
        limites = (coincidencia.span() for coincidencia in re.finditer(re.escape(fragmento), bloque))
    for inicio, fin in limites:
        anterior = separador.split(bloque[:inicio])[-1]
        siguiente = separador.split(bloque[fin:], maxsplit=1)[0]
        if anterior.endswith((".", "!", "?")) and fragmento[:1].isspace():
            anterior = ""
        if fragmento.endswith((".", "!", "?")) and siguiente[:1].isspace():
            siguiente = ""
        yield _texto(anterior + fragmento + siguiente)


def _coincide_fecha(citada: str, mencion: Mencion, evidencia: Evidencia) -> bool:
    try:
        # RCP conserva su diagnóstico de fecha incompatible si se transcribió
        # literalmente una fecha inválida y no se añadió una fecha del hecho.
        candidata = fecha_dmy(mencion.valor)
    except ValueError:
        return mencion.fecha_hecho is None and citada == mencion.valor and bool(re.fullmatch(_DMY, citada))
    try:
        if _fecha_documentada(citada) != candidata:
            return False
        hecho = mencion.fecha_hecho
        if hecho is not None and (hecho.precision != "dia" or "fecha_hecho" not in evidencia.aporta
                                  or _fecha_documentada(_texto(hecho.expresion)) != candidata):
            return False
        documento = evidencia.fecha_documento
        # La fecha del informe puede ser posterior. Nunca sustituye a la del hecho.
        return (documento is None or documento.precision != "dia"
                or candidata <= _fecha_documentada(_texto(documento.expresion)))
    except ValueError:
        return False


def _fecha_documentada(expresion: str) -> date:
    if re.fullmatch(_ISO, expresion):
        return date.fromisoformat(expresion)
    natural = re.fullmatch(_FECHA_NATURAL, expresion)
    if natural:
        dia, mes, anio = natural.groups()
        return date(int(anio), _MESES.index(mes) + 1, int(dia))
    return fecha_dmy(expresion)


def _respalda_linea(
    pasaje: str, mencion: Mencion, evidencia: Evidencia, ordinal: int, hecho: str, valor: str,
) -> bool:
    if mencion.polaridad != "afirmada":
        return False
    nombre = ("primera", "segunda", "tercera")[ordinal - 1]
    linea = rf"(?:{nombre}|{ordinal}(?:\.?ª|a)?) línea"
    qt = r"(?: de quimioterapia)?"
    literal = re.escape(valor)
    if hecho == "esquema":
        return not _VALOR_DUDOSO.search(valor) and any(re.fullmatch(patron, pasaje) for patron in (
            rf"se administró {literal} como {linea}{qt}",
            rf"{linea}{qt}(?: administrada)?[:,] (?:esquema )?{literal}",
            rf"se reproduce el mismo episodio: {linea} administrada, (?:esquema )?{literal}",
        ))
    if hecho == "ciclos":
        recuento = re.fullmatch(rf"({_CANTIDAD})(?: ciclos?)?", valor)
        if recuento is None:
            return False
        cantidad = rf"{re.escape(recuento[1])} ciclos?"
        return any(re.fullmatch(patron, pasaje) for patron in (
            rf"(?:recibió|se administraron) {cantidad} de (?:la )?{linea}{qt}",
            rf"{linea}: recibió {cantidad}{qt}",
            rf"en (?:la )?{linea}{qt} se administraron {cantidad}",
        ))

    construccion = {
        "inicio": rf"(?:inicio efectivo de (?:la )?{linea}{qt}|inició (?:la )?{linea}{qt}|"
                  rf"{linea}: inició quimioterapia)",
        "progresion": rf"(?:en [0-9]{{4}} consta )?progresión "
                      rf"(?:de |atribuida explícitamente a (?:la )?){linea}{qt}",
        "seguimiento": rf"(?:el )?último seguimiento de (?:la )?{linea}"
                       rf"(?: de (?:quimioterapia|[\w+-]+))?(?: fue)?",
    }[hecho]
    enlace = r"(?: el)?" if hecho == "seguimiento" else " el"
    fecha = re.fullmatch(rf"{construccion}{enlace} (?P<fecha>{_FECHA})", pasaje)
    return fecha is not None and _coincide_fecha(fecha["fecha"], mencion, evidencia)


def _respalda_fin(pasaje: str, mencion: Mencion, valor: str) -> bool:
    if mencion.polaridad == "afirmada" and valor in {"sí", "si"}:
        patrones = (_CIERRE_COMPLETO,)
    elif (mencion.polaridad, valor) in {("afirmada", "no"), ("negada", "curso completado")}:
        patrones = _CIERRE_INCOMPLETO
    else:
        return False
    return any(re.fullmatch(_ENCABEZADO_EPISODIO + patron, pasaje) for patron in patrones)


def _respalda_mencion(mencion: Mencion, bloques: dict, identidad: tuple, linea: tuple | None) -> bool:
    if mencion.sujeto != "paciente" or not isinstance(mencion.valor, str):
        return False
    valor = _texto(mencion.valor)
    if not valor:
        return False

    def respalda(pasaje: str, evidencia: Evidencia) -> bool:
        if identidad == _DPYD:
            return (mencion.polaridad == "afirmada" and not _VALOR_DUDOSO.search(valor)
                    and not _FENOTIPO_DUDOSO.search(valor)
                    and re.fullmatch(
                        r"fenotipo dpyd(?: del paciente| confirmado| en la misma evaluación)?: "
                        + re.escape(valor), pasaje) is not None)
        if identidad == _FIN:
            return _respalda_fin(pasaje, mencion, valor)
        ordinal, hecho = linea
        return _respalda_linea(pasaje, mencion, evidencia, ordinal, hecho, valor)

    citas = [e for e in mencion.evidencias if "mencion" in e.aporta]
    return bool(citas) and all(
        respalda(_texto(e.fragmento), e)
        and all(respalda(pasaje, e) for pasaje in _pasajes(e.fragmento, bloques[clave_bloque(e.referencia)], e.referencia))
        for e in citas
    )


def comprobar_respaldo(
    variable: Definicion, propuesta: PropuestaVariable, bloques: dict,
) -> PropuestaVariable:
    identidad = (variable.id, variable.referencia)
    linea = _REFERENCIAS_LINEA.get(variable.referencia)
    if linea is not None:
        ordinal, hecho = linea
        base = _IDS_LINEA[hecho]
        id_esperado = base if linea == (1, "seguimiento") else f"{base}_{ordinal}"
        if variable.id != id_esperado:
            linea = None
    if identidad not in (_DPYD, _FIN) and linea is None:
        return propuesta

    degradadas = {
        m.id for m in propuesta.menciones
        if m.rol == "candidato" and not _respalda_mencion(m, bloques, identidad, linea)
    }
    if not degradadas:
        return propuesta
    return propuesta.model_copy(update={
        "menciones": [
            m.model_copy(update={"rol": "contextual", "valor": None, "fecha_hecho": None,
                                 "unidad": None, "temporalidad": None})
            if m.id in degradadas else m for m in propuesta.menciones
        ],
        "relaciones": [
            r.model_copy(update={"tipo": "incierta"})
            if degradadas.intersection((r.primera_id, r.segunda_id)) else r
            for r in propuesta.relaciones
        ],
        # Aunque sobreviva otro candidato, el conjunto original requiere revisión.
        "motivo_contextual": (propuesta.motivo_contextual or "").strip()
        or "Las citas conservadas no acreditan el valor y su vínculo con el hecho solicitado.",
    })
