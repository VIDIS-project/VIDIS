"""Cotejo conservador de las propuestas explícitas del lote #106.

Solo se inspeccionan las citas de la propuesta y su contexto inmediato para
detectar cortes dentro de una frase. Las citas de atribución dudosa se conservan
como contexto. Este módulo no busca hechos nuevos en la documentación.
"""

from itertools import combinations
import re
from unicodedata import combining, normalize

from .contracts.clinico import Mencion, Relacion
from .motor_extraccion import Definicion, PropuestaVariable
from .validacion_propuesta import clave_bloque


_GRADOS = {
    433: "anemia", 435: "leucopenia", 439: "trombocitopenia", 441: "nauseas",
    442: "vomitos", 443: "mucositis", 444: "diarrea", 445: "neuropatia",
    448: "sindrome mano-pie", 449: "alopecia",
}
_AJUSTES = {
    425: ("reduccion", "redujo"), 426: ("reduccion", "redujo"), 427: ("reduccion", "redujo"),
    428: ("aumento", "aumento"), 429: ("aumento", "aumento"), 430: ("aumento", "aumento"),
    431: ("retraso", "retraso"), 432: ("retraso", "retraso"),
}
_BINARIOS = {425, 428, 431}
_CICLOS_AJUSTE = {426, 429}
_CANTIDADES_AJUSTE = {427, 430}
_REFERENCIA = re.compile(r"cu04/106/v1/(\d+)/definicion")
_ORDINALES = ("primera", "segunda", "tercera", "cuarta", "quinta", "sexta", "septima", "octava", "novena", "decima")
# Se aplica también al pasaje original para detectar continuaciones fuera de la cita.
_CONTINUACION_NUMERICA = (
    r"(?:\s+|\s*[(.,/–—+±-]\s*|\s+(?:o|u|y|a|hasta)\s+(?:(?:grado|ciclo|un|una)\s+)?)[+-]?\d"
)
_CICLO = re.compile(r"\bciclo\s+(\d+)\b")
_LINEA = re.compile(rf"\b(?:({'|'.join(_ORDINALES)})\s+linea|linea\s+(?:de tratamiento\s+)?(\d+)\b)")
_DOSIS = r"(?:la\s+)?dosis\b"
_CANTIDAD = r"\d+(?:[.,]\d+)?\s*(?:%|(?:[uµμ]g|mg|g|ml|ui)(?:\s*/\s*(?:kg|m[²2]))?\b)"
_DURACION = (
    r"(?:\d+|un[oa]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)"
    r"\s+(?:horas?|dias?|semanas?|mes(?:es)?)"
)
_FECHA = r"\d{1,2}/\d{1,2}(?:/\d{4})?"
_ENCABEZADO = rf"(?:(?:{_FECHA}:\s*)?(?:{_LINEA.pattern},\s*)?ciclo\s+\d+:\s*)?"
_ENCUADRE_DIRECTO = re.compile(
    rf"{_ENCABEZADO}(?:el\s+{_FECHA}\s+)?(?:(?:en el|al) paciente\s+)?"
)
_CORTE_FECHADO = re.compile(rf",\s*(?=el\s+{_FECHA}\s+)")
_CICLO_FINAL = r"(?:\s+en\s+(?:el\s+)?ciclo\s+\d+)?"
_FARMACO_FINAL = r"(?:\s+de\s+[a-z][a-z0-9-]*)?"
_CAMBIO_VERBAL = r"(?:en\s+)?(?:(?:un|una)\s+)?"
_CAMBIO_NOMINAL = r"(?:de|del|en)\s+(?:(?:un|una)\s+)?"
_REALIZACION = r"(?:documentad[ao]|realizad[ao]|efectiv[ao])\b"
# El punto y coma solo separa hechos cuando a continuación empieza una
# construcción autónoma reconocible. Una alternativa sigue en la cláusula.
_INICIO_HECHO = "|".join((*_GRADOS.values(), *(nombre for nombre, _ in _AJUSTES.values())))
_CORTE = re.compile(rf"[!?]|\.(?=\s|$)|;(?=\s*{_ENCUADRE_DIRECTO.pattern}(?:se|{_INICIO_HECHO})\b)")
_NEGACION = re.compile(r"\b(?:no|sin|niega|descarta)\b")
_INCIERTO = re.compile(r"\b(?:plan\w*|previst\w*|program\w*|prescri\w*|consider\w*|sospech\w*|posible|pendiente|riesgo|si\s+fuera)\b")
_OTRO_SUJETO = re.compile(r"\b(?:familiar|madre|padre|herman[oa]|hij[oa]|otro paciente)\b")


def _normalizar(texto: str) -> str:
    return "".join(c for c in normalize("NFD", texto.casefold()) if not combining(c))


def _numeros_aislados(patron: re.Pattern, texto: str) -> list[str]:
    numeros = list(patron.finditer(texto))
    if any(re.match(_CONTINUACION_NUMERICA, texto[m.end():]) for m in numeros):
        return []
    return [m[1] for m in numeros]


def _episodio(texto: str) -> tuple[frozenset[str], frozenset[str]]:
    lineas = frozenset(str(_ORDINALES.index(m[1]) + 1) if m[1] else m[2] for m in _LINEA.finditer(texto))
    ciclos = frozenset(_numeros_aislados(_CICLO, texto))
    return lineas, ciclos


def _literal(aguja: str, texto: str) -> bool:
    return bool(aguja and re.search(rf"(?<!\w){re.escape(aguja)}(?!\w)", texto))


def _formas_ajuste(fila: int) -> tuple[str, str]:
    sustantivo, verbo = _AJUSTES[fila]
    return rf"\bse\s+{verbo}\s+{_DOSIS}", rf"\b{sustantivo}\s+de\s+{_DOSIS}"


def _respalda_ajuste(fila: int, polaridad: str, valor: str, clausula: str) -> bool:
    verbal, nominal = _formas_ajuste(fila)
    if polaridad == "negada":
        return (
            fila in _BINARIOS and valor == "no"
            and re.fullmatch(rf"(?:no\s+{verbal}|(?:sin|no\s+hubo)\s+{nominal}){_CICLO_FINAL}", clausula)
            is not None
        )
    if polaridad != "afirmada":
        return False

    magnitud_verbal = rf"\s+{_CAMBIO_VERBAL}(?P<verbal>{_CANTIDAD}){_FARMACO_FINAL}"
    magnitud_nominal = rf"\s+{_CAMBIO_NOMINAL}(?P<nominal>{_CANTIDAD})"
    if fila in _CANTIDADES_AJUSTE:
        ajuste = re.fullmatch(
            rf"(?:{verbal}{magnitud_verbal}|{nominal}{magnitud_nominal}\s+{_REALIZACION}){_CICLO_FINAL}",
            clausula,
        )
        return ajuste is not None and valor == (ajuste["verbal"] or ajuste["nominal"])

    if fila in {431, 432}:
        # Conserva el detalle directo ya revisable. Una causa breve se
        # coteja como texto, sin interpretarla como duración.
        detalle = re.fullmatch(
            rf"{verbal}\s+(?:(?:(?:en|por)\s+)?(?P<duracion>{_DURACION})|por\s+(?P<causa>[a-z-]+)){_CICLO_FINAL}",
            clausula,
        )
        if fila == 432:
            return detalle is not None and valor == (detalle["duracion"] or detalle["causa"])
        if detalle is not None:
            return valor == "si"

    realizado = re.fullmatch(
        rf"(?:{verbal}(?:{magnitud_verbal})?|{nominal}(?:{magnitud_nominal})?\s+{_REALIZACION}){_CICLO_FINAL}",
        clausula,
    )
    return realizado is not None and valor == "si"


def _clausulas_directas(texto: str) -> list[str]:
    # Se admite un encabezado de episodio y fechas explícitas. Cualquier otro
    # encuadre queda unido al predicado y debe encajar en la construcción directa.
    texto = texto.strip().rstrip(".;!").rstrip()
    return [_ENCUADRE_DIRECTO.sub("", parte.strip(), count=1) for parte in _CORTE_FECHADO.split(texto)]


def _respalda(fila: int, mencion: Mencion, cita: str, pasaje: str) -> bool:
    if mencion.valor is None or mencion.sujeto != "paciente":
        return False
    valor = _normalizar(str(mencion.valor))
    if fila in {422, 423}:
        if (
            mencion.polaridad != "afirmada" or _OTRO_SUJETO.search(pasaje)
            or _INCIERTO.search(pasaje) or _NEGACION.search(pasaje)
        ):
            return False
        if fila == 422:
            return bool(_LINEA.fullmatch(valor) and _literal(valor, cita))
        return _numeros_aislados(_CICLO, cita) == [valor]

    cita_directa = _clausulas_directas(cita)
    original_directo = _clausulas_directas(pasaje)
    if fila in _GRADOS:
        if mencion.polaridad != "afirmada" or valor not in {"1", "2", "3", "4", "5"}:
            return False
        efecto = re.escape(_GRADOS[fila])
        grado = rf"(?:(?:el paciente\s+)?presenta\s+)?{efecto}\s*:?\s+ctcae\s+grado\s+{valor}"
        return all(re.fullmatch(grado, clausula) for clausula in cita_directa + original_directo)

    # La cabecera puede acreditar el ciclo del ajuste, además de un
    # complemento final. El hecho y su valor se cotejan por separado.
    if fila in _CICLOS_AJUSTE:
        if not (_CICLO.fullmatch(valor) and _literal(valor, cita)):
            return False
        valor, fila = "si", fila - 1
    return all(
        _respalda_ajuste(fila, mencion.polaridad, valor, clausula)
        for clausula in cita_directa + original_directo
    )


def _pasajes(fragmento: str, bloque: str):
    """Conserva el contexto de la frase incluso si la cita omite su negación."""
    fragmento, bloque = _normalizar(fragmento), _normalizar(bloque)
    if not fragmento:
        return
    cortes = tuple(_CORTE.finditer(bloque))
    for coincidencia in re.finditer(rf"(?<!\w){re.escape(fragmento)}", bloque):
        inicio = max((x.end() for x in cortes if x.end() <= coincidencia.start()), default=0)
        fin = next((x.end() for x in cortes if x.start() >= coincidencia.end()), len(bloque))
        yield bloque[inicio:fin]


def _contiene_hecho(fila: int, pasaje: str) -> bool:
    if fila in _AJUSTES:
        verbal, nominal = _formas_ajuste(fila)
        return bool(re.search(rf"{verbal}|{nominal}", pasaje))
    return fila in _GRADOS and _literal(_GRADOS[fila], pasaje)


def _comprobar_mencion(fila, mencion, bloques):
    contexto = _episodio(_normalizar(" ".join(e.fragmento for e in mencion.evidencias)))
    declarado = _episodio(_normalizar(mencion.temporalidad or ""))
    # Las palabras del modelo no pueden aportar una línea o ciclo ausente de las citas.
    if any(len(partes) > 1 for partes in contexto) or any(d - c for d, c in zip(declarado, contexto)):
        return None
    respaldo = None
    for evidencia in mencion.evidencias:
        cita = _normalizar(evidencia.fragmento)
        episodio = _episodio(cita)
        bloque = bloques[clave_bloque(evidencia.referencia)]
        pasajes = list(_pasajes(evidencia.fragmento.rstrip(";!?."), bloque))
        if "mencion" not in evidencia.aporta:
            # Una cita auxiliar puede aportar solo una fecha. Si también
            # contiene el hecho, su contenido material debe ser compatible.
            for pasaje in pasajes:
                if _contiene_hecho(fila, pasaje) and (
                    any(p - c for p, c in zip(_episodio(pasaje), contexto))
                    or not _respalda(fila, mencion, pasaje, pasaje)
                ):
                    return None
            continue
        if len(episodio[1]) != 1 or episodio != contexto or not pasajes or not all(
            _episodio(pasaje) == episodio and _respalda(fila, mencion, cita, pasaje) for pasaje in pasajes
        ):
            return None
        if respaldo is None:
            linea = _LINEA.search(cita)
            ciclo, = episodio[1]
            literal_linea = evidencia.fragmento[linea.start():linea.end()] if linea else None
            etiqueta = ", ".join(filter(None, (literal_linea, f"ciclo {ciclo}")))
            respaldo = episodio, etiqueta
    return respaldo


def _misma_ocurrencia(fila: int, primera: Mencion, segunda: Mencion, bloques: dict) -> bool:
    if (primera.valor, primera.polaridad, primera.fecha_hecho) != (
        segunda.valor, segunda.polaridad, segunda.fecha_hecho
    ):
        return False
    # Una cita común debe localizar una ocurrencia única. Puede contener
    # varios ajustes distintos incluso si es un fragmento literal único.
    if primera.evidencias != segunda.evidencias or any(
        bloques[clave_bloque(e.referencia)].count(e.fragmento) != 1 for e in primera.evidencias
    ):
        return False
    if fila not in _AJUSTES:
        return True
    ajustes = "|".join(_formas_ajuste(fila))
    return sum(len(re.findall(ajustes, _normalizar(e.fragmento))) for e in primera.evidencias) == 1


def comprobar_episodios(variable: Definicion, propuesta: PropuestaVariable, bloques: dict) -> PropuestaVariable:
    referencia = _REFERENCIA.fullmatch(variable.referencia)
    if referencia is None:
        return propuesta
    fila = int(referencia[1])
    if fila not in {422, 423, *_GRADOS, *_AJUSTES}:
        return propuesta

    menciones, episodios = [], {}
    for mencion in propuesta.menciones:
        respaldo = _comprobar_mencion(fila, mencion, bloques) if mencion.rol == "candidato" else None
        if respaldo is not None:
            episodio, etiqueta = respaldo
            episodios[mencion.id] = episodio
            mencion = mencion.model_copy(update={"temporalidad": etiqueta})
        else:
            mencion = mencion.model_copy(update={"rol": "contextual", "valor": None, "temporalidad": None})
        menciones.append(mencion)

    originales = {frozenset((r.primera_id, r.segunda_id)): r.tipo for r in propuesta.relaciones}
    candidatos = {m.id: m for m in menciones if m.id in episodios}
    relaciones = []
    for primera, segunda in combinations(episodios, 2):
        izquierda, derecha = episodios[primera], episodios[segunda]
        tipo = originales.get(frozenset((primera, segunda)), "incierta")
        if any(a and b and a.isdisjoint(b) for a, b in zip(izquierda, derecha)):
            tipo = "hechos_distintos"
        elif not izquierda[0] or izquierda != derecha:
            tipo = "incierta"
        elif tipo == "mismo_hecho" and not _misma_ocurrencia(fila, candidatos[primera], candidatos[segunda], bloques):
            tipo = "incierta"
        relaciones.append(Relacion(primera_id=primera, segunda_id=segunda, tipo=tipo))

    motivo = propuesta.motivo_contextual
    if menciones and not episodios and not motivo:
        motivo = "Las citas conservadas no acreditan el dato y su vínculo con el episodio."
    candidato_sin_vinculo = any(m.rol == "candidato" and m.id not in episodios for m in propuesta.menciones)
    return propuesta.model_copy(update={
        "menciones": menciones, "relaciones": relaciones, "motivo_contextual": motivo,
        "seleccion_temporal_pendiente": propuesta.seleccion_temporal_pendiente or (bool(episodios) and candidato_sin_vinculo) or any(
            relacion.tipo in {"hechos_distintos", "incierta"} for relacion in relaciones
        ),
    })
