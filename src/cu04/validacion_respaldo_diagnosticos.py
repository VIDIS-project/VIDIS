"""Contrasta las propuestas del lote 101 con el pasaje documental que citan."""

import re
from collections.abc import Iterator

from .config import normalizar_etiqueta
from .contracts.clinico import Evidencia, Mencion
from .contracts.documental import CitaPropuestaTexto
from .motor_extraccion import Definicion, PropuestaVariable
from .validacion_propuesta import clave_bloque, dejar_como_contexto


_TUMOR = r"(?:del )?[úu]nico tumor del estudio"
_EDAD = r"(?P<edad>[0-9]+[ \t]+años)"
_LOCALIZACION = r"(?P<sitio>[\w]+(?:[ \t]+[\w]+)*)"
_DIAGNOSTICO = rf"diagn[óo]stico {_TUMOR}:\s*{_LOCALIZACION},\s*a los {_EDAD}"
# Los símbolos pueden quedar fuera de O3. Se exige forma de símbolo y se
# excluyen los calificadores incluso si el informe los escribe en mayúsculas.
_GEN = (
    r"(?P<gen>(?!(?:no|posible(?:mente)?|probable(?:mente)?|aparentemente|"
    r"presuntamente|supuestamente|pendiente|dudosa)\b)"
    r"(?:(?-i:[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)|Biallelic MMR))"
)
_MUTACION = r"(?:mutaci[óo]n|variante) germinal patog[ée]nica"
_GEN_VINCULADO = rf"(?: (?:en )?{_GEN})?"
_GENETICA = (
    rf"{_MUTACION}{_GEN_VINCULADO} confirmada(?P<paciente> (?:en el|del) paciente)?",
    rf"(?P<paciente>en el paciente )?se confirm[óo] una {_MUTACION}{_GEN_VINCULADO}",
)
_CODIGO = r'(?:"(?P<entrecomillado>[^"]+)"|«(?P<entrecomillado_es>[^»]+)»|(?P<codigo>[\w./:+-]+))'
_CAMPOS = {
    "c_digo_openlis": (2, "codigo", (rf"c[óo]digo OpenLis(?: del paciente)?:\s*{_CODIGO}",)),
    "c_digo_fpgmx1": (3, "codigo", (rf"c[óo]digo FPGMX(?: del paciente)?:\s*{_CODIGO}",)),
    "sexo": (39, "sexo", (r"sexo(?: registrado)?(?: del paciente)?:\s*(?P<sexo>hombre|mujer)",)),
    "mutaci_n_germinal_identifi": (33, "mutacion", _GENETICA),
    "gen_es": (34, "gen", _GENETICA),
    "edad_diagn_stico": (308, "edad", (_DIAGNOSTICO, rf"edad al diagn[óo]stico {_TUMOR}:\s*{_EDAD}")),
    "localizaci_n_tumor": (310, "sitio", (_DIAGNOSTICO, rf"localizaci[óo]n primaria {_TUMOR}:\s*{_LOCALIZACION}")),
}

_SEPARADOR = re.compile(r"[;\r\n]+|[.!?](?=\s|$)")
_CONTINUACION = re.compile(
    r";\s*(?:o\b|u\b|y/o\b|por confirmar\b|sin confirmar\b|sustituid[oa]\b)", re.IGNORECASE,
)
_TUMORES_COMPETIDORES = re.compile(
    r"\b(?:(?:dos|varios|m[úu]ltiples) tumores primarios|"
    r"(?:segundo|otro) (?:tumor primario|primario)|dos diagn[óo]sticos candidatos)\b", re.IGNORECASE,
)
_AMBITO = re.compile(
    r"(?im)^[ \t]*(?:(?P<paciente>informe del paciente|paciente)\s*:|"
    r"(?P<ajeno>antecedentes familiares|informe gen[ée]tico familiar|(?:informe de (?:su |la |el )?)?"
    r"(?:familiar(?:es)?|madre|padre|herman[oa]|hij[oa]|c[óo]nyuge|otro paciente)|"
    r"se descart[óo]|se sospecha|se desconoce si|no se ha confirmado|por confirmar|por verificar)\s*(?::|;|$))"
)
_PATRONES = {
    campo: (fila, dato, tuple(re.compile(patron, re.IGNORECASE) for patron in patrones))
    for campo, (fila, dato, patrones) in _CAMPOS.items()
}
_MOTIVO = "Las citas conservadas no acreditan el valor y su vínculo con el hecho solicitado."


def _clausulas(bloque: str) -> Iterator[tuple[int, int]]:
    inicio = 0
    for separador in _SEPARADOR.finditer(bloque):
        # La interrogación delimita la pregunta en el original, incluso si
        # el motor ha recortado el signo en la cita.
        if separador[0] != "?":
            yield inicio, separador.start()
        inicio = separador.end()
    yield inicio, len(bloque)


def _ambito(texto: str, ambito: bool | None) -> bool | None:
    for encabezado in _AMBITO.finditer(texto):
        ambito = encabezado["paciente"] is not None
    return ambito


def _literal(dato: str, match: re.Match) -> str | None:
    if dato == "codigo":
        return match["codigo"] or match["entrecomillado"] or match["entrecomillado_es"]
    if dato == "mutacion":
        return "sí"
    texto = match[dato]
    if dato == "edad" or texto is None:
        return texto
    valor = normalizar_etiqueta(texto)
    if dato == "sitio" and valor == "sarcoma" and "edad" in match.groupdict():
        # En esta construcción puede tratarse solamente de la histología.
        return None
    return valor


def _coincide(dato: str, valor: str, match: re.Match, ambito: bool | None, opciones: set[str]) -> bool:
    if dato in ("gen", "mutacion") and not (ambito or match["paciente"]):
        return False
    return valor == _literal(dato, match) and (not opciones or valor in opciones)


def _respalda_ocurrencia(
    bloque: str, intervalo: tuple[int, int], precedente: bool | None, dato: str, patrones: tuple,
    valor: str, opciones: set[str],
) -> bool:
    for inicio, fin in _clausulas(bloque):
        pasaje = bloque[inicio:fin]
        # La cita debe cubrir la cláusula que acredita el hecho. El bloque original
        # establece sus límites e incluye continuaciones que el motor pudo omitir.
        if not pasaje.strip() or not (
            intervalo[0] <= inicio + len(pasaje) - len(pasaje.lstrip())
            and intervalo[1] >= inicio + len(pasaje.rstrip())
        ):
            continue
        ambito = _ambito(bloque[:inicio], precedente)
        if ambito is False or _CONTINUACION.match(bloque, fin):
            continue
        for patron in patrones:
            match = patron.fullmatch(pasaje.strip())
            if match and _coincide(dato, valor, match, ambito, opciones):
                return True
    return False


def _respalda_cita(
    evidencia: Evidencia, bloques: dict, precedentes: dict, dato: str, patrones: tuple,
    valor: str, opciones: set[str],
) -> bool:
    referencia = evidencia.referencia
    clave = clave_bloque(referencia)
    bloque = bloques[clave]
    if isinstance(referencia, CitaPropuestaTexto):
        intervalos = [(referencia.inicio, referencia.fin)]
    else:
        cita = re.escape(evidencia.fragmento)
        # PDF identifica el bloque. Si hay ocurrencias repetidas, ninguna puede
        # pertenecer a un sujeto o hecho incompatible.
        intervalos = [match.span(1) for match in re.finditer(rf"(?=({cita}))", bloque)]
    return bool(intervalos) and all(
        _respalda_ocurrencia(bloque, intervalo, precedentes[clave], dato, patrones, valor, opciones)
        for intervalo in intervalos
    )


def _respalda(
    mencion: Mencion, bloques: dict, precedentes: dict, dato: str, patrones: tuple, opciones: set[str],
) -> bool:
    if (mencion.rol != "candidato" or mencion.sujeto != "paciente" or mencion.polaridad != "afirmada"
            or not isinstance(mencion.valor, str) or mencion.fecha_hecho is not None or mencion.unidad is not None):
        return False
    valor = mencion.valor if dato in ("codigo", "edad") else normalizar_etiqueta(mencion.valor)
    citas = [evidencia for evidencia in mencion.evidencias if "mencion" in evidencia.aporta]
    return bool(citas) and all(
        _respalda_cita(cita, bloques, precedentes, dato, patrones, valor, opciones) for cita in citas
    )


def _contexto_escalar(
    bloques: dict, precedentes: dict, dato: str, patrones: tuple,
) -> tuple[bool, bool]:
    """Busca impedimentos en las mismas formas verificables, sin producir menciones."""
    if dato in ("gen", "mutacion"):
        return False, False
    valores = set()
    tumores_competidores = False
    for clave, bloque in bloques.items():
        for inicio, fin in _clausulas(bloque):
            if _ambito(bloque[:inicio], precedentes[clave]) is False:
                continue
            pasaje = bloque[inicio:fin].strip()
            if dato in ("edad", "sitio") and _TUMORES_COMPETIDORES.search(pasaje):
                tumores_competidores = True
            for patron in patrones:
                match = patron.fullmatch(pasaje)
                if match and (literal := _literal(dato, match)) is not None:
                    valores.add(literal)
    return len(valores) > 1, tumores_competidores


def requiere_respaldo_diagnostico(variable: Definicion) -> bool:
    especificacion = _PATRONES.get(variable.id)
    return (especificacion is not None
            and variable.referencia == f"cu04/101/fila-{especificacion[0]}/definicion")


def comprobar_respaldo_diagnosticos(
    variable: Definicion, propuesta: PropuestaVariable, bloques: dict,
) -> PropuestaVariable:
    if not requiere_respaldo_diagnostico(variable):
        return propuesta
    _, dato, patrones = _PATRONES[variable.id]

    # Solo se utiliza contexto del mismo documento, en el orden entregado por DOC.
    precedentes = {}
    por_documento = {}
    for clave, bloque in bloques.items():
        precedentes[clave] = por_documento.get(clave[0])
        por_documento[clave[0]] = _ambito(bloque, precedentes[clave])

    opciones = {normalizar_etiqueta(etiqueta) for etiqueta in variable.criterios.get("options", {}).values()}
    discrepancia, tumores_competidores = _contexto_escalar(bloques, precedentes, dato, patrones)
    degradadas = {
        mencion.id for mencion in propuesta.menciones
        if (mencion.rol == "candidato" or mencion.valor is not None)
        and (tumores_competidores or not _respalda(mencion, bloques, precedentes, dato, patrones, opciones))
    }
    if degradadas or propuesta._pistas_revision:
        propuesta = propuesta.model_copy(update={
            "menciones": [
                dejar_como_contexto(mencion) if mencion.id in degradadas else mencion
                for mencion in propuesta.menciones
            ],
            "relaciones": [
                relacion.model_copy(update={"tipo": "incierta"})
                if degradadas.intersection((relacion.primera_id, relacion.segunda_id)) else relacion
                for relacion in propuesta.relaciones
            ],
            "motivo_contextual": (propuesta.motivo_contextual or "").strip() or _MOTIVO,
        })
        # Las pistas recuperadas antes de CLI carecen de una cita comprobada.
        # Los resultados de otras definiciones conservan su política de revisión.
        propuesta._pistas_revision = ()
    if (discrepancia and not propuesta.motivo_contextual and not propuesta.seleccion_temporal_pendiente
            and any(mencion.rol == "candidato" for mencion in propuesta.menciones)
            and not any(relacion.tipo == "contradiccion" for relacion in propuesta.relaciones)):
        propuesta = propuesta.model_copy(update={
            "motivo_contextual": "La documentación contiene valores incompatibles para el mismo campo.",
        })
    return propuesta
