"""Motor de reglas explícitas: suelo de referencia del arnés de extracción.

Este módulo implementa ``MotorReglas``, la única familia de motor que se ejecuta
en esta entrega. Recorre los documentos y bloques que entrega DOC-001 buscando
los términos declarados en ``Definicion.terminos`` y aplica reglas explícitas,
una por familia del vocabulario sintético de la spec: negación, sospecha,
sujeto familiar, fechas, contradicción, ausencia, repetición, abreviaturas y
evidencia entre documentos.

Límites deliberados de esta implementación:

- No hace NLP. No hay análisis sintáctico, ni modelos, ni heurísticas
  estadísticas: solo expresiones regulares sobre el texto normalizado.
- No abre red, no descarga pesos y no usa validadores de modelos. Usa las
  dataclasses del contrato ya modelado.
- No resuelve reglas médicas. Un término encontrado no es un diagnóstico: el
  motor solo conserva el contexto que el bloque declara.
- Es el suelo de referencia contra el que se compararán los enfoques con
  modelo. No es un sistema clínico ni una propuesta de producción.

Cada resultado se construye con ``ResultadoClinico``, ``Mencion``, ``Evidencia``
y ``Cobertura`` de ``cli_rcp.modelo_dataclasses`` y debe superar
``comprobar_integridad``. ``SalidaMotor`` no lleva ``entrada_documental_id``, así
que no se puede validar tal cual: este módulo incluye el adaptador que la
envuelve en ``SalidaClinica`` y la valida con el contrato clínico. El registro
``MOTORES`` permite al arnés resolver un motor por nombre.

El orden de clasificación importa: «no se descarta» contiene «se descarta», así
que la sospecha se evalúa antes que la negación. Sin ese orden, una hipótesis se
convertiría en una negación, que es justo el error que la spec prohíbe.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Literal

from experiments.formato_intermedio_poc.cli_rcp.contrato import comprobar_integridad
from experiments.formato_intermedio_poc.contrato import ErrorIntegridad
from experiments.formato_intermedio_poc.cli_rcp.modelo_dataclasses import (
    Cobertura,
    Evidencia,
    FechaDocumentada,
    Mencion,
    Relacion,
    ResultadoClinico,
    SalidaClinica,
)
from experiments.formato_intermedio_poc.modelo_dataclasses import (
    Documento,
    ElementoRecuperado,
    EntradaDocumental,
    Pagina,
    ReferenciaDocumental,
)

from .contrato import Definicion, EntradaMotor, EstadoEjecucion, SalidaMotor

Polaridad = Literal["afirmada", "negada", "sospechada", "indeterminada"]
Sujeto = Literal["paciente", "familiar", "otra_persona", "no_determinado"]
Rol = Literal["candidato", "contextual"]

_MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

_PATRON_DIA = re.compile(rf"\b(\d{{1,2}}) de ({'|'.join(_MESES)}) de (\d{{4}})\b")
_PATRON_MES = re.compile(rf"\b({'|'.join(_MESES)}) de (\d{{4}})\b")
_PATRON_ANIO = re.compile(r"\b(\d{4})\b")
_PATRON_DOCUMENTO_CITADO = re.compile(r"\b(?:indicad[ao]s? en|segun|remite a)\s+([a-z]\d+)\b")
_PATRON_VALOR = r"{termino}\s*:\s*(-?\d+(?:[.,]\d+)?)\s*([a-z]+)?"


def _normalizar(texto: str) -> str:
    """Minúsculas sin diacríticos, para comparar sin alterar el original.

    El fragmento que se guarda en la evidencia es siempre el texto original del
    bloque. La normalización solo sirve para localizar términos y reglas.
    """
    descompuesto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(caracter for caracter in descompuesto if not unicodedata.combining(caracter))


@dataclass(frozen=True)
class Familia:
    """Familia de reglas explícitas del vocabulario sintético.

    Cada familia agrupa los patrones que la identifican. Las familias que no se
    resuelven buscando texto (ausencia, repetición) se evalúan comparando
    apariciones y se declaran igual, para que el conjunto completo sea
    inspeccionable desde ``FAMILIAS`` y no una lista de intenciones en prosa.
    """

    nombre: str
    descripcion: str
    patrones: tuple[re.Pattern[str], ...] = ()

    def coincide(self, texto_normalizado: str) -> bool:
        return any(patron.search(texto_normalizado) for patron in self.patrones)


INDETERMINADA = Familia(
    "indeterminada",
    "Región ilegible o lectura no soportada: no se puede afirmar ni negar",
    (re.compile(r"\bilegible\b"), re.compile(r"\bno legible\b"), re.compile(r"\bregion sin texto\b")),
)
SOSPECHA = Familia(
    "sospecha",
    "Sospecha o hipótesis que no confirma el diagnóstico",
    (
        re.compile(r"\bsospecha\b"),
        re.compile(r"\bno se descarta\b"),
        re.compile(r"\bposible\b"),
        re.compile(r"\bpendiente de estudio\b"),
        re.compile(r"\bhipotesis\b"),
    ),
)
NEGACION = Familia(
    "negacion",
    "Negación explícita del hecho documentado",
    (
        re.compile(r"\bno presenta\b"),
        re.compile(r"\bse descarta\b"),
        re.compile(r"\bniega\b"),
        re.compile(r"\bno se ha documentado\b"),
    ),
)
SUJETO_FAMILIAR = Familia(
    "sujeto_familiar",
    "La mención se refiere a un familiar y no al paciente",
    (
        re.compile(r"\bmadre\b"),
        re.compile(r"\bpadre\b"),
        re.compile(r"\bherman[oa]\b"),
        re.compile(r"\bfamiliar"),
        re.compile(r"\bprimo"),
        re.compile(r"\babuel[oa]\b"),
        re.compile(r"\bti[oa]\b"),
    ),
)
SUJETO_OTRA_PERSONA = Familia(
    "sujeto_otra_persona",
    "La mención se refiere a una persona distinta del paciente y de su familia",
    (re.compile(r"\bacompanante\b"), re.compile(r"\bcuidador"), re.compile(r"\botro paciente\b")),
)
FECHAS = Familia(
    "fechas",
    "Fecha del hecho con su precisión declarada",
    (_PATRON_DIA, _PATRON_MES, _PATRON_ANIO),
)
CONTRADICCION = Familia(
    "contradiccion",
    "Afirmación explícita y negación del mismo hecho en el mismo ámbito",
    (re.compile(r"\bse confirma\b"), re.compile(r"\bconfirma\b")),
)
AUSENCIA = Familia(
    "ausencia",
    "Declaración explícita de que el dato no consta: ausencia documental, no negación clínica",
    (
        re.compile(r"\bno consta\b"),
        re.compile(r"\bno se documenta\b"),
        re.compile(r"\bno se ha documentado\b"),
        re.compile(r"\bsin mencion"),
        re.compile(r"\bsin datos\b"),
    ),
)
REPETICION = Familia(
    "repeticion",
    "El bloque declara reproducir un hecho ya descrito en otro documento",
    (
        re.compile(r"\bse reproduce\b"),
        re.compile(r"\bmismo episodio\b"),
        re.compile(r"\bya descrit[oa]\b"),
        re.compile(r"\bcomo se describe en\b"),
    ),
)
ABREVIATURAS = Familia(
    "abreviaturas",
    "Abreviatura resuelta en el documento o sin resolver",
    (re.compile(r"\bsignifica\b"), re.compile(r"\babreviatura\b"), re.compile(r"\bsigla\b")),
)
EVIDENCIA_ENTRE_DOCUMENTOS = Familia(
    "evidencia_entre_documentos",
    "El hecho o su fecha se indican en otro documento",
    (
        re.compile(r"\bindicad[ao]s? en\b"),
        re.compile(r"\bsegun\b"),
        re.compile(r"\bremite a\b"),
        re.compile(r"\bfecha del\b"),
    ),
)

FAMILIAS: tuple[Familia, ...] = (
    INDETERMINADA,
    SOSPECHA,
    NEGACION,
    SUJETO_FAMILIAR,
    SUJETO_OTRA_PERSONA,
    FECHAS,
    CONTRADICCION,
    AUSENCIA,
    REPETICION,
    ABREVIATURAS,
    EVIDENCIA_ENTRE_DOCUMENTOS,
)


def _fecha(texto: str) -> FechaDocumentada | None:
    """Primera fecha del bloque con su precisión, o ``None`` si no hay ninguna.

    Es la familia de fechas: se prueban día, mes y año en ese orden y se queda
    con la coincidencia más temprana. Así «El 3 de marzo de 2026» no se degrada
    a «2026» y la precisión declarada no se pierde.
    """
    normalizado = _normalizar(texto)
    candidatas: list[tuple[int, int, str, str]] = []
    for patron, precision in zip(FECHAS.patrones, ("dia", "mes", "anio")):
        for coincidencia in patron.finditer(normalizado):
            candidatas.append(
                (coincidencia.start(), coincidencia.end(), coincidencia.group(0), precision)
            )
    if not candidatas:
        return None
    _, _, expresion, precision = min(candidatas, key=lambda c: (c[0], -(c[1] - c[0])))
    return FechaDocumentada(expresion=expresion, precision=precision)


_NO_ES_UNIDAD = frozenset({"de", "del", "en", "el", "la", "los", "las", "y", "e", "o", "u", "al", "a", *_MESES})


def _valor(texto_normalizado: str, termino_normalizado: str) -> tuple[str | int | float | None, str | None]:
    """Valor y unidad que siguen al término en un bloque con formato «término: valor».

    Solo se acepta la forma «término: número unidad» con una unidad que no sea
    una preposición ni un mes. Así «afección Alfa: 6 de julio de 2020» no se
    convierte en el valor 6 con unidad «de»: esa cifra es una fecha, no un dato.
    """
    patron = re.compile(_PATRON_VALOR.format(termino=re.escape(termino_normalizado)))
    coincidencia = patron.search(texto_normalizado)
    if coincidencia is None:
        return None, None
    bruto, unidad = coincidencia.group(1), coincidencia.group(2)
    if unidad is None or unidad in _NO_ES_UNIDAD:
        return None, None
    numero = bruto.replace(",", ".")
    if numero.isdigit():
        return int(numero), unidad
    try:
        return float(numero), unidad
    except ValueError:
        return bruto, unidad


def _temporalidad(texto_normalizado: str) -> str | None:
    """Contexto temporal declarado por el bloque, sin inventar categorías."""
    if "antecedente" in texto_normalizado:
        return "antecedente"
    if "actual" in texto_normalizado or "vigente" in texto_normalizado:
        return "actual"
    return None


def _abreviaturas_resueltas(documento: Documento) -> set[str]:
    """Abreviaturas que el propio documento define con «X significa Y»."""
    resueltas: set[str] = set()
    patron = re.compile(r"\b([a-z]{2,})\s+significa\b")
    for pagina in documento.paginas:
        for elemento in pagina.elementos:
            normalizado = _normalizar(elemento.contenido or "")
            for coincidencia in patron.finditer(normalizado):
                resueltas.add(coincidencia.group(1))
    return resueltas


# El dos puntos no separa cláusulas: «Marcador Gamma: 5 unidades» es una sola
# unidad de sentido y partirla destruiría la forma «término: valor».
_SEPARADOR_CLAUSULA = re.compile(r"(?<=[.;])\s+")


def _clausulas(texto: str) -> list[str]:
    """Segmentos del bloque. Se clasifica por segmento, no por el bloque entero.

    Un bloque puede mezclar un antecedente histórico y una negación actual
    («Antecedente de afección Alfa en 2019. En la valoración de 2026 no
    presenta afección Alfa»). Clasificar el bloque entero como negación perdería
    la afirmación histórica. La evidencia sigue siendo el bloque completo, que
    es lo que hace verificable la cita; solo la clasificación es local.
    """
    segmentos: list[str] = []
    inicio = 0
    for separador in _SEPARADOR_CLAUSULA.finditer(texto):
        segmentos.append(texto[inicio : separador.start()])
        inicio = separador.end()
    segmentos.append(texto[inicio:])
    return [segmento for segmento in segmentos if segmento.strip()]


@dataclass(frozen=True)
class _Aparicion:
    """Coincidencia de un término en un bloque, con su clasificación contextual."""

    documento: Documento
    pagina: Pagina
    elemento: ElementoRecuperado
    texto: str
    termino: str
    polaridad: Polaridad
    sujeto: Sujeto
    rol: Rol
    clausula: str = ""
    fecha: FechaDocumentada | None = None
    valor: str | int | float | None = None
    unidad: str | None = None
    temporalidad: str | None = None
    fecha_ajena: _Aparicion | None = None
    motivo: str | None = None

    @property
    def referencia(self) -> ReferenciaDocumental:
        return ReferenciaDocumental(
            documento_id=self.documento.id,
            pagina=self.pagina.numero,
            elemento_id=self.elemento.id,
        )


def _clasificar(
    clausula: str, termino: str, abreviaturas: set[str], resueltas: set[str]
) -> tuple[Polaridad, Sujeto, Rol, str | None]:
    """Polaridad, sujeto y rol de una aparición, con el orden de reglas documentado.

    Se clasifica la cláusula que contiene el término, no el bloque entero, para
    no arrastrar el contexto de una frase vecina.
    """
    normalizado = _normalizar(clausula)
    termino_normalizado = _normalizar(termino)

    # La sospecha va antes que la negación: «no se descarta» contiene «se descarta».
    if INDETERMINADA.coincide(normalizado):
        polaridad: Polaridad = "indeterminada"
    elif SOSPECHA.coincide(normalizado):
        polaridad = "sospechada"
    elif NEGACION.coincide(normalizado):
        polaridad = "negada"
    else:
        polaridad = "afirmada"

    # La ausencia documental explícita («no consta») no es una negación clínica.
    # La spec §5.5 exige aplicar el criterio de ausencia, no informar una
    # negación: se marca indeterminada y nunca se eleva a candidato.
    es_ausencia_explicita = AUSENCIA.coincide(normalizado)

    if SUJETO_FAMILIAR.coincide(normalizado):
        sujeto: Sujeto = "familiar"
    elif SUJETO_OTRA_PERSONA.coincide(normalizado):
        sujeto = "otra_persona"
    else:
        # La spec §7 fija el paciente como sujeto por defecto de los escenarios.
        sujeto = "paciente"

    motivo: str | None = None
    es_bloque_de_fecha = normalizado.startswith("fecha")
    es_bloque_de_definicion = ABREVIATURAS.coincide(normalizado)
    abreviatura_sin_resolver = termino_normalizado in abreviaturas and termino_normalizado not in resueltas

    if es_bloque_de_fecha or es_bloque_de_definicion:
        rol: Rol = "contextual"
    elif es_ausencia_explicita:
        rol = "contextual"
        motivo = "El bloque declara que el dato no consta: ausencia documental"
    elif abreviatura_sin_resolver:
        rol = "contextual"
        motivo = "Abreviatura sin resolver en el documento"
    elif sujeto != "paciente":
        rol = "contextual"
    else:
        rol = "candidato"

    return polaridad, sujeto, rol, motivo


def _patron_termino(termino: str) -> re.Pattern[str]:
    return re.compile(rf"\b{re.escape(_normalizar(termino))}\b")


def _apariciones(documentos: list[Documento], definicion: Definicion) -> list[_Aparicion]:
    """Recorre documentos y bloques buscando los términos de la definición."""
    terminos = sorted(
        {termino for termino in definicion.terminos if termino.strip()},
        key=len,
        reverse=True,
    )
    abreviaturas = {_normalizar(abreviatura) for abreviatura in definicion.abreviaturas if abreviatura.strip()}
    if not terminos:
        return []

    apariciones: list[_Aparicion] = []
    for documento in documentos:
        resueltas = _abreviaturas_resueltas(documento)
        for pagina in documento.paginas:
            for elemento in pagina.elementos:
                texto = elemento.contenido or ""
                if not texto.strip():
                    continue
                normalizado = _normalizar(texto)
                # La cláusula se separa en el texto original y se normaliza
                # después. Normalizar primero y usar los desplazamientos sobre
                # el original desplazaría las posiciones cuando la normalización
                # cambia la longitud (ligaduras, «ß», signos combinados).
                for clausula_original in _clausulas(texto):
                    clausula = _normalizar(clausula_original)
                    vistos: set[str] = set()
                    for termino in terminos:
                        if termino in vistos:
                            continue
                        if not _patron_termino(termino).search(clausula):
                            continue
                        vistos.add(termino)
                        polaridad, sujeto, rol, motivo = _clasificar(
                            clausula, termino, abreviaturas, resueltas
                        )
                        valor, unidad = _valor(clausula, _normalizar(termino))
                        apariciones.append(
                            _Aparicion(
                                documento=documento,
                                pagina=pagina,
                                elemento=elemento,
                                texto=texto,
                                termino=termino,
                                polaridad=polaridad,
                                sujeto=sujeto,
                                rol=rol,
                                clausula=clausula,
                                fecha=_fecha(clausula) or _fecha(normalizado),
                                valor=valor,
                                unidad=unidad,
                                temporalidad=_temporalidad(clausula) or _temporalidad(normalizado),
                                motivo=motivo,
                            )
                        )
    return apariciones


def _documento_citado(texto: str) -> str | None:
    """Identificador del documento que el bloque cita como fuente de la fecha.

    Se exige que el bloque pertenezca a la familia de evidencia entre documentos
    (``EVIDENCIA_ENTRE_DOCUMENTOS``) y además nombre un documento. Un bloque que
    solo mencione una fecha no remite a ninguna otra fuente.
    """
    normalizado = _normalizar(texto)
    if not EVIDENCIA_ENTRE_DOCUMENTOS.coincide(normalizado):
        return None
    coincidencia = _PATRON_DOCUMENTO_CITADO.search(normalizado)
    return coincidencia.group(1) if coincidencia else None


def _resolver_fechas_ajenas(apariciones: list[_Aparicion]) -> list[_Aparicion]:
    """Completa la fecha de un hecho cuando el bloque la remite a otro documento.

    Es la familia de evidencia entre documentos: el bloque que afirma el hecho y
    el bloque que documenta la fecha son distintos y ambos se conservan.
    """
    resueltas: list[_Aparicion] = []
    for aparicion in apariciones:
        if aparicion.fecha is not None or aparicion.rol != "candidato":
            resueltas.append(aparicion)
            continue
        citado = _documento_citado(aparicion.texto)
        if citado is None:
            resueltas.append(aparicion)
            continue
        termino = _normalizar(aparicion.termino)
        fuente = next(
            (
                otra
                for otra in apariciones
                if otra.documento.id.casefold() == citado
                and otra.fecha is not None
                and termino in _normalizar(otra.texto)
            ),
            None,
        )
        if fuente is None:
            resueltas.append(aparicion)
            continue
        resueltas.append(replace(aparicion, fecha=fuente.fecha, fecha_ajena=fuente))
    return resueltas


def _evidencias(aparicion: _Aparicion) -> list[Evidencia]:
    """Evidencias de la mención: el bloque propio y, si procede, el de la fecha.

    La fecha se atribuye al bloque que realmente la contiene. Cuando el hecho y
    la fecha están en documentos distintos (CA16), el bloque del hecho no
    declara ``fecha_hecho``: atribuirle una fecha que no aparece en su texto
    sería justo la evidencia inventada que la spec prohíbe.
    """
    aporta = ["mencion"]
    if aparicion.fecha is not None and aparicion.fecha_ajena is None:
        aporta.append("fecha_hecho")
    propias = [
        Evidencia(
            referencia=aparicion.referencia,
            fragmento=aparicion.texto,
            aporta=aporta,
            fecha_documento=None,
        )
    ]
    if aparicion.fecha_ajena is None:
        return propias
    return propias + [
        Evidencia(
            referencia=aparicion.fecha_ajena.referencia,
            fragmento=aparicion.fecha_ajena.texto,
            aporta=["fecha_hecho"],
            fecha_documento=None,
        )
    ]


def _mencion(aparicion: _Aparicion, indice: int) -> Mencion:
    """Mención del contrato. ``Mencion`` no tiene campo de motivo: el motivo de
    una abreviatura sin resolver se eleva al resultado, no se inventa aquí."""
    return Mencion(
        id=f"M{indice}",
        rol=aparicion.rol,
        polaridad=aparicion.polaridad,
        sujeto=aparicion.sujeto,
        evidencias=_evidencias(aparicion),
        valor=aparicion.valor,
        unidad=aparicion.unidad,
        temporalidad=aparicion.temporalidad,
        fecha_hecho=aparicion.fecha,
    )


def _relaciones(apariciones: list[_Aparicion], menciones: list[Mencion]) -> list[Relacion]:
    """Relaciones entre menciones del mismo término en documentos distintos.

    Tres desenlaces posibles, en el orden que fija la spec §5.4:

    - texto idéntico: el mismo hecho repetido (``mismo_hecho``);
    - texto distinto y fechas documentadas distintas: dos hechos distintos
      (``hechos_distintos``);
    - texto distinto sin poder decidir: relación incierta (``incierta``).

    Nunca se fusionan dos menciones como un único acontecimiento demostrado ni
    se declara corroboración independiente por repetir el mismo texto.
    """
    por_termino: dict[str, list[int]] = {}
    for indice, aparicion in enumerate(apariciones):
        if aparicion.rol != "candidato":
            continue
        por_termino.setdefault(_normalizar(aparicion.termino), []).append(indice)

    relaciones: list[Relacion] = []
    for indices in por_termino.values():
        documentos = {apariciones[indice].documento.id for indice in indices}
        if len(documentos) < 2:
            continue
        primera = menciones[indices[0]]
        for indice in indices[1:]:
            segunda = menciones[indice]
            primera_aparicion = apariciones[indices[0]]
            segunda_aparicion = apariciones[indice]
            # La familia de repetición: si el bloque declara reproducir el hecho
            # («se reproduce el mismo episodio descrito en D1»), la relación es
            # el mismo hecho aunque el texto no coincida literalmente (CA08).
            declara_reproduccion = REPETICION.coincide(
                _normalizar(segunda_aparicion.texto)
            ) or REPETICION.coincide(_normalizar(primera_aparicion.texto))
            if (
                {primera.polaridad, segunda.polaridad} == {"afirmada", "negada"}
                and primera.fecha_hecho is not None
                and segunda.fecha_hecho is not None
                and primera.fecha_hecho.expresion == segunda.fecha_hecho.expresion
            ):
                # Discrepancia demostrada sobre el mismo hecho y ámbito: la
                # relación se declara como contradicción y ambas menciones se
                # conservan. No se elige una arbitrariamente (spec §5.4).
                tipo = "contradiccion"
            elif (
                _normalizar(primera_aparicion.texto) == _normalizar(segunda_aparicion.texto)
                or declara_reproduccion
            ):
                tipo = "mismo_hecho"
            elif (
                primera.valor is not None
                and segunda.valor is not None
                and primera.fecha_hecho is not None
                and segunda.fecha_hecho is not None
                and primera.fecha_hecho.expresion != segunda.fecha_hecho.expresion
            ):
                # Dos mediciones con valor y fecha distintas son hechos distintos
                # (CA11): no se consideran contradicción por diferir en el tiempo.
                tipo = "hechos_distintos"
            else:
                # Una afirmación sin valor en fechas distintas puede ser un hecho
                # persistente o episodios distintos; sin regla que lo decida, la
                # relación queda incierta (CA20) y no se afirma que hubo dos.
                tipo = "incierta"
            relaciones.append(
                Relacion(primera_id=primera.id, segunda_id=segunda.id, tipo=tipo)
            )
    return relaciones


def _clave_hecho(mencion: Mencion) -> str | None:
    return mencion.fecha_hecho.expresion if mencion.fecha_hecho is not None else None


def _hay_contradiccion(candidatos: list[Mencion], apariciones: list[_Aparicion]) -> bool:
    """Afirmación y negación del mismo hecho en el mismo ámbito temporal.

    Solo se declara contradicción cuando ambas partes comparten una fecha
    documentada. Sin fecha común no se puede afirmar que el ámbito sea el mismo:
    la spec pide entonces «posible discrepancia con ámbito incierto», no una
    contradicción demostrada. CA09 (misma fecha) sí la cumple; CA04 (2019 frente
    a 2026) no debe declararla.

    La familia de contradicción exige además que la parte afirmativa sea una
    afirmación explícita («se confirma»), no una simple mención: una sospecha
    frente a una negación es ambigüedad, no contradicción.
    """
    por_clave: dict[str, set[str]] = {}
    afirmaciones_explicitas: set[str] = set()
    for mencion, aparicion in zip(candidatos, _candidatos(apariciones)):
        clave = _clave_hecho(mencion)
        if clave is None:
            continue
        por_clave.setdefault(clave, set()).add(mencion.polaridad)
        if mencion.polaridad == "afirmada" and CONTRADICCION.coincide(_normalizar(aparicion.clausula)):
            afirmaciones_explicitas.add(clave)
    return any(
        "negada" in polaridades and clave in afirmaciones_explicitas
        for clave, polaridades in por_clave.items()
    )


def _candidatos(apariciones: list[_Aparicion]) -> list[_Aparicion]:
    """Apariciones candidatas, en el mismo orden que las menciones candidatas."""
    return [aparicion for aparicion in apariciones if aparicion.rol == "candidato"]


def _cobertura(documentos: list[Documento], incidencias: list) -> Cobertura:
    return Cobertura(
        documentos_evaluados=[documento.id for documento in documentos],
        incidencias=incidencias,
        desenlace_busqueda="terminada",
    )


def _paginas_limitadas(documentos: list[Documento]) -> bool:
    return any(pagina.estado != "contenido_disponible" for documento in documentos for pagina in documento.paginas)


def _resultado(definicion: Definicion, indice: int, documental: EntradaDocumental) -> ResultadoClinico:
    """Resultado de una variable: localiza, clasifica y decide el estado."""
    documentos = [documento for documento in documental.documentos if documento.estado_validacion == "admitido"]
    ids = {documento.id for documento in documentos}
    incidencias = [
        incidencia
        for incidencia in documental.incidencias
        if incidencia.referencia is None or incidencia.referencia.documento_id in ids
    ]
    cobertura = _cobertura(documentos, incidencias)
    identidad = f"R-{indice + 1}-{definicion.id}"

    if not definicion.terminos:
        return ResultadoClinico(
            id=identidad,
            variable_id=definicion.id,
            definicion_ref=definicion.id,
            cobertura=cobertura,
            evaluacion="definicion_insuficiente",
            estado=None,
            motivo="La definición no declara términos que localizar",
        )

    # «No encontrado» exige cobertura real y estado global con contenido. Si
    # DOC-001 no deja contenido utilizable, el resultado es insuficiencia, no
    # ausencia: la spec prohíbe convertir la falta de lectura en un hallazgo.
    if documental.estado_global == "sin_contenido_utilizable" or not documentos:
        return ResultadoClinico(
            id=identidad,
            variable_id=definicion.id,
            definicion_ref=definicion.id,
            cobertura=cobertura,
            evaluacion="evaluada",
            estado="ambiguo_o_insuficiente",
            motivo="La entrada no tiene contenido utilizable en el ámbito evaluado",
        )

    apariciones = _resolver_fechas_ajenas(_apariciones(documentos, definicion))

    # El ámbito solicitado se aplica sobre las apariciones, no sobre las
    # menciones ya construidas: filtrar después desalinearía el índice que usan
    # ``_mencion`` y ``_relaciones`` y asignaría a una mención la evidencia de
    # otra. Si el ámbito no discrimina ninguna aparición, se conservan todas y
    # se deja constancia de la selección temporal pendiente.
    if definicion.ambito_temporal:
        ambito = _normalizar(definicion.ambito_temporal)
        filtradas = [
            aparicion
            for aparicion in apariciones
            if aparicion.rol != "candidato"
            or (
                aparicion.fecha is not None
                and ambito in _normalizar(aparicion.fecha.expresion)
            )
        ]
        if any(aparicion.rol == "candidato" for aparicion in filtradas):
            apariciones = filtradas

    menciones = [_mencion(aparicion, posicion + 1) for posicion, aparicion in enumerate(apariciones)]
    candidatos = [mencion for mencion in menciones if mencion.rol == "candidato"]

    fechas = {mencion.fecha_hecho.expresion for mencion in candidatos if mencion.fecha_hecho is not None}
    pendiente = len(fechas) > 1 and not definicion.ambito_temporal

    # La definición puede exigir un valor numérico. Sin ese valor no hay hecho
    # sustentado que informar: se degrada a insuficiencia en lugar de afirmar un
    # hecho cuya cifra no consta.
    sin_valor_exigido = definicion.exige_valor and not any(
        mencion.valor is not None for mencion in candidatos
    )

    if _hay_contradiccion(candidatos, apariciones):
        estado = "contradictorio"
        motivo = "Afirmación explícita y negación del mismo hecho en el mismo ámbito"
    elif sin_valor_exigido:
        estado = "ambiguo_o_insuficiente"
        motivo = "La definición exige un valor y las menciones localizadas no lo aportan"
    elif any(mencion.polaridad in ("afirmada", "sospechada") for mencion in candidatos):
        estado = "respaldado"
        motivo = None
    elif any(mencion.polaridad == "negada" for mencion in candidatos):
        estado = "negacion_documentada"
        motivo = None
    elif any(mencion.polaridad == "indeterminada" for mencion in candidatos):
        # La mención cae en una región ilegible: no se puede afirmar ni negar, y
        # el motivo lo dice en lugar de presentarlo como ausencia (spec §5.5).
        estado = "ambiguo_o_insuficiente"
        motivo = "Hay una región no legible en el ámbito evaluado: no se puede afirmar ni negar"
    elif _paginas_limitadas(documentos):
        estado = "ambiguo_o_insuficiente"
        motivo = "Cobertura limitada: hay páginas sin contenido legible en el ámbito evaluado"
    elif candidatos:
        estado = "ambiguo_o_insuficiente"
        motivo = "Las menciones localizadas no permiten afirmar ni negar el hecho"
    else:
        estado = "no_encontrado"
        motivo = "Sin mención aplicable en los bloques evaluados"

    return ResultadoClinico(
        id=identidad,
        variable_id=definicion.id,
        definicion_ref=definicion.id,
        cobertura=cobertura,
        evaluacion="evaluada",
        estado=estado,
        ambito_temporal=definicion.ambito_temporal,
        seleccion_temporal_pendiente=pendiente,
        motivo=motivo,
        menciones=menciones,
        relaciones=_relaciones(apariciones, menciones),
    )


@dataclass(frozen=True)
class MotorReglas:
    """Motor de reglas explícitas: sin NLP, sin red y sin dependencias nuevas.

    Implementa el puerto ``MotorExtraccion``. Es el suelo de referencia: mide
    lo que unas reglas declaradas pueden medir, no lo que un modelo clínico
    debería hacer.
    """

    nombre: str = "reglas"

    def extraer(self, entrada: EntradaMotor) -> SalidaMotor:
        documental = entrada.entrada

        if documental.estado_global == "entrada_no_admitida":
            return SalidaMotor(
                motor=self.nombre,
                estado="ejecutado",
                bloqueado=True,
                motivo="La entrada documental no fue admitida por DOC-001",
            )

        if entrada.variables is None:
            return SalidaMotor(
                motor=self.nombre,
                estado="ejecutado",
                bloqueado=True,
                motivo="No se proporcionó la selección de variables",
            )

        if not entrada.variables:
            return SalidaMotor(
                motor=self.nombre,
                estado="ejecutado",
                avisos=("Selección de variables vacía: no hay resultados que producir",),
            )

        resultados = tuple(
            _resultado(definicion, indice, documental)
            for indice, definicion in enumerate(entrada.variables)
        )
        return SalidaMotor(motor=self.nombre, estado="ejecutado", resultados=resultados)


@dataclass(frozen=True)
class Validacion:
    """Resultado de adaptar y validar la salida de un motor.

    El arnés no puede validar un ``SalidaMotor`` directamente con
    ``comprobar_integridad``: ese tipo no lleva ``entrada_documental_id`` y la
    comprobación falla con ``AttributeError``. El adaptador envuelve primero los
    resultados en ``SalidaClinica``. Esta estructura conserva el resultado de la
    validación sin lanzar: un motor con una salida inconsistente se registra como
    inválido en lugar de tumbar toda la evaluación.

    ``motivo`` es el motivo de bloqueo del motor cuando lo hay; ``errores``
    recoge los problemas de integridad detectados. ``valida`` y ``bloqueado`` son
    independientes: un motor puede estar bloqueado (no ejecutó) y su salida ser
    válida porque no devolvió resultados, o estar bloqueado y aun así devolver
    resultados inconsistentes, en cuyo caso ``valida`` es ``False``. El arnés
    necesita distinguir ambos casos para no confundir «no ejecutado» con «salida
    incorrecta».
    """

    motor: str
    estado: EstadoEjecucion
    valida: bool
    bloqueado: bool = False
    motivo: str | None = None
    clinica: SalidaClinica | None = None
    errores: tuple[str, ...] = ()

    @property
    def resultados(self) -> tuple[ResultadoClinico, ...]:
        """Resultados del motor, sin pasar por la envoltura clínica."""
        if self.clinica is None:
            return ()
        return tuple(self.clinica.resultados)


@dataclass(frozen=True)
class AdaptadorValidacion:
    """Adapta la salida de un motor al contrato clínico y la valida.

    ``SalidaMotor`` y ``SalidaClinica`` no son el mismo tipo: el primero es lo
    que devuelve el puerto y no conoce la entrada documental; el segundo es el
    tipo que el contrato clínico valida. El adaptador es el único punto donde se
    cruzan, de modo que los motores no dependen de la validación y el arnés no
    depende de la forma interna de cada motor.
    """

    def adaptar(self, entrada: EntradaMotor, salida: SalidaMotor) -> SalidaClinica:
        """Envuelve los resultados en ``SalidaClinica`` y la valida.

        Lanza ``ErrorIntegridad`` si la salida no cumple el contrato. Es la
        variante estricta, para pruebas y para quien quiera el fallo inmediato.
        """
        clinica = SalidaClinica(
            entrada_documental_id=entrada.entrada.id,
            resultados=list(salida.resultados),
        )
        comprobar_integridad(clinica, entrada.entrada)
        return clinica

    def validar(self, entrada: EntradaMotor, salida: SalidaMotor) -> Validacion:
        """Adapta y valida sin lanzar; devuelve el resultado con sus errores.

        Es la variante que usa el arnés: una salida inválida se registra con su
        error y no interrumpe la evaluación del resto de motores y casos. Se
        valida siempre, incluso una salida bloqueada: un motor bloqueado debe
        devolver cero resultados, y si devolviera alguno inconsistente eso también
        es un fallo que el informe debe mostrar.
        """
        clinica = SalidaClinica(
            entrada_documental_id=entrada.entrada.id,
            resultados=list(salida.resultados),
        )
        try:
            comprobar_integridad(clinica, entrada.entrada)
        except ErrorIntegridad as error:
            return Validacion(
                motor=salida.motor,
                estado=salida.estado,
                valida=False,
                bloqueado=salida.bloqueado,
                motivo=salida.motivo,
                clinica=clinica,
                errores=(str(error),),
            )
        return Validacion(
            motor=salida.motor,
            estado=salida.estado,
            valida=True,
            bloqueado=salida.bloqueado,
            motivo=salida.motivo,
            clinica=clinica,
        )


def salida_bloqueada(
    nombre: str,
    motivo: str,
    *,
    estado: EstadoEjecucion = "ejecutado",
) -> SalidaMotor:
    """Salida de un motor que no puede ejecutar, con el motivo declarado.

    Evita que cada familia repita la misma construcción y garantiza que
    ``bloqueado`` y ``motivo`` viajen siempre juntos: una salida bloqueada sin
    motivo no dice nada al lector del informe.
    """
    if not motivo.strip():
        raise ValueError("Una salida bloqueada exige un motivo no vacío")
    return SalidaMotor(motor=nombre, estado=estado, bloqueado=True, motivo=motivo)


def salida_no_ejecutada(
    nombre: str,
    estado: EstadoEjecucion,
    motivo: str,
) -> SalidaMotor:
    """Salida de un motor diseñado que no se ejecutó por hardware o autorización.

    No es un cero: es una celda sin medición. ``estado`` debe ser uno de los dos
    estados de no ejecución; ``ejecutado`` se rechaza para no disfrazar una
    ejecución fallida como una ausencia de recurso.
    """
    if estado == "ejecutado":
        raise ValueError("Una salida no ejecutada no puede declararse 'ejecutado'")
    if not motivo.strip():
        raise ValueError("Una salida no ejecutada exige un motivo no vacío")
    return SalidaMotor(motor=nombre, estado=estado, bloqueado=True, motivo=motivo)


# Registro de motores. Solo hay una familia ejecutable en esta entrega. El
# registro existe para que el arnés elija motor por nombre sin conocer las
# clases, y para que añadir una familia no cambie el arnés, los casos ni las
# métricas: cambiar de familia cambia la implementación registrada, no el
# puerto ``MotorExtraccion``. Se registran instancias y no clases para que
# ``MOTORES['reglas'].extraer(entrada)`` funcione tal cual; los motores
# registrados deben ser sin estado propio (``MotorReglas`` lo es: es una
# dataclass congelada sin campos mutables), porque se comparten entre
# evaluaciones.
MOTORES: dict[str, MotorExtraccion] = {
    "reglas": MotorReglas(),
}


def motores_disponibles() -> tuple[str, ...]:
    """Nombres de los motores registrados, en orden estable."""
    return tuple(MOTORES)


def motor_por_nombre(nombre: str) -> MotorExtraccion:
    """Instancia registrada con ese nombre.

    Un nombre desconocido falla aquí y no en mitad de una evaluación: el arnés
    no debe producir una tabla de métricas con motores que nunca existieron.
    """
    if nombre not in MOTORES:
        disponibles = ", ".join(motores_disponibles())
        raise ValueError(f"Motor desconocido: {nombre!r}. Disponibles: {disponibles}")
    return MOTORES[nombre]


def registrar_motor(nombre: str, motor: MotorExtraccion) -> None:
    """Registra una familia de motor por nombre.

    Permite añadir una familia (LLM local, LLM alojado, híbrido) sin tocar el
    arnés, los casos ni las métricas. Se rechaza sobrescribir un nombre ya
    registrado: dos motores con el mismo nombre harían que la tabla de resultados
    no dijera qué se midió. El motor debe implementar ``extraer`` y declarar un
    ``nombre`` no vacío.
    """
    if not nombre.strip():
        raise ValueError("El nombre del motor no puede estar vacío")
    if nombre in MOTORES:
        raise ValueError(f"Motor ya registrado: {nombre!r}")
    if not callable(getattr(motor, "extraer", None)):
        raise TypeError(f"El motor {nombre!r} no implementa 'extraer'")
    if not str(getattr(motor, "nombre", "")).strip():
        raise ValueError(f"El motor {nombre!r} no declara nombre")
    MOTORES[nombre] = motor


def crear_motor(nombre: str = "reglas") -> MotorExtraccion:
    """Instancia nueva del motor registrado con ese nombre.

    A diferencia de ``motor_por_nombre``, que devuelve la instancia compartida del
    registro, esta función construye una instancia nueva a partir de su tipo. Sirve
    para una ejecución aislada que no debe compartir estado con el registro.
    """
    registrado = motor_por_nombre(nombre)
    return type(registrado)()


__all__ = [
    "AdaptadorValidacion",
    "FAMILIAS",
    "Familia",
    "MOTORES",
    "MotorReglas",
    "Validacion",
    "crear_motor",
    "motor_por_nombre",
    "motores_disponibles",
    "registrar_motor",
    "salida_bloqueada",
    "salida_no_ejecutada",
]
