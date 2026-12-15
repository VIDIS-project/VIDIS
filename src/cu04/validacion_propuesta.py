"""Verifica propuestas sobre la vista de bloques que recibió el motor."""

import re
from collections import Counter

from .contracts.clinico import Mencion, PistaRevision
from .contracts.integridad_clinica import ErrorCitaLiteral, comprobar_fragmento_literal
from .contracts.documental import CitaPropuestaTexto, ReferenciaBloqueTexto
from .diagnosticos import Codigo, MENSAJES
from .motor_extraccion import PropuestaVariable, PropuestaVariableTexto


def clave_bloque(ref):
    if isinstance(ref, ReferenciaBloqueTexto):
        return None, None, ref.bloque_id
    return ref.documento_id, ref.pagina, ref.elemento_id


def propuesta_fallida(variable_id, codigo, desenlace="fallida"):
    propuesta = PropuestaVariable(
        variable_id=variable_id, desenlace_busqueda=desenlace,
        bloques_evaluados=[], motivo_contextual=MENSAJES[codigo],
    )
    propuesta._diagnosticos = (codigo,)
    return propuesta


def pista_de_mencion(mencion, bloques: dict, *, identificador: str | None = None) -> PistaRevision:
    ubicaciones = {}
    for evidencia in mencion.evidencias:
        ref = evidencia.referencia
        clave = clave_bloque(ref)
        if ref.region is None and clave in bloques:
            ubicaciones[clave] = ref
    return PistaRevision(
        id=identificador if identificador is not None else mencion.id,
        valor=mencion.valor, unidad=mencion.unidad, polaridad=mencion.polaridad,
        sujeto=mencion.sujeto, fecha_hecho=mencion.fecha_hecho, bloques=list(ubicaciones.values()),
    )


_SUJETO_FAMILIAR = re.compile(
    r"(?im)^\s*(?:familiar(?:es)?|antecedentes familiares|madre|padre|herman[oa]|hij[oa])\s*:"
)


def _resolver_cita_texto(evidencia, original: str, mencion):
    ref = evidencia.referencia
    fragmento = evidencia.fragmento
    if not fragmento.strip():
        return None, Codigo.CITA
    if ref.inicio is None:
        inicio = original.find(fragmento)
        if inicio < 0:
            return None, Codigo.CITA
        if original.find(fragmento, inicio + 1) >= 0:
            return None, Codigo.CITA_AMBIGUA
        fin = inicio + len(fragmento)
    else:
        inicio, fin = ref.inicio, ref.fin
        if fin is None or not 0 <= inicio < fin <= len(original) or original[inicio:fin] != fragmento:
            return None, Codigo.CITA_INTERVALO

    if mencion.sujeto == "paciente":
        inicio_linea = max(original.rfind("\n", 0, inicio), original.rfind("\r", 0, inicio)) + 1
        if _SUJETO_FAMILIAR.search(original[inicio_linea:fin]):
            return None, Codigo.SUJETO
    return evidencia.model_copy(update={
        "referencia": CitaPropuestaTexto(bloque_id=ref.bloque_id, inicio=inicio, fin=fin),
    }), None


def dejar_como_contexto(mencion: Mencion) -> Mencion:
    return mencion.model_copy(update={"rol": "contextual", "valor": None, "fecha_hecho": None,
                                     "unidad": None, "temporalidad": None})


def validar_bloques(
    propuesta: PropuestaVariable, bloques: dict, *, recuperar_pistas: bool = False,
    exigir_todas_las_citas: bool = False,
) -> PropuestaVariable:
    """Conserva las partes verificadas y declara explícitamente cualquier rechazo."""
    errores = set()
    solapadas = {clave_bloque(r) for r in propuesta.bloques_evaluados} & {
        clave_bloque(r) for r in propuesta.bloques_parciales
    }

    def referencias(originales):
        validas = []
        for ref in originales:
            clave = clave_bloque(ref)
            if getattr(ref, "region", None) is not None:
                errores.add(Codigo.COBERTURA_REGION)
            elif clave not in bloques:
                errores.add(Codigo.COBERTURA_REFERENCIA)
            elif clave in solapadas or (isinstance(ref, ReferenciaBloqueTexto) and ref in validas):
                errores.add(Codigo.COBERTURA_SOLAPADA)
            else:
                validas.append(ref)
        return validas

    completos = referencias(propuesta.bloques_evaluados)
    parciales = referencias(propuesta.bloques_parciales)
    examinados = {clave_bloque(r) for r in completos + parciales}
    frecuencias = Counter(m.id for m in propuesta.menciones)
    menciones = []
    degradadas = set()
    pistas = list(propuesta._pistas_revision)

    for mencion in propuesta.menciones:
        if frecuencias[mencion.id] > 1:
            errores.add(Codigo.DUPLICADA)
            continue
        evidencias = []
        for evidencia in mencion.evidencias:
            ref = evidencia.referencia
            clave = clave_bloque(ref)
            if getattr(ref, "region", None) is not None or clave not in examinados:
                errores.add(Codigo.EVIDENCIA_REFERENCIA)
                continue
            if isinstance(ref, CitaPropuestaTexto):
                resuelta, error = _resolver_cita_texto(evidencia, bloques[clave], mencion)
                if error is not None:
                    errores.add(error)
                    continue
                evidencias.append(resuelta)
                continue
            try:
                comprobar_fragmento_literal(evidencia.fragmento, bloques[clave], ("evidencias",))
            except ErrorCitaLiteral:
                errores.add(Codigo.CITA)
                continue
            evidencias.append(evidencia)
        partes = {parte for evidencia in evidencias for parte in evidencia.aporta}
        if "mencion" not in partes:
            if len(evidencias) == len(mencion.evidencias):
                errores.add(Codigo.MENCION)
            if recuperar_pistas and mencion.valor is not None:
                pistas.append(pista_de_mencion(mencion, bloques))
            continue
        if mencion.fecha_hecho is not None and "fecha_hecho" not in partes:
            errores.add(Codigo.FECHA)
            if recuperar_pistas and mencion.valor is not None:
                pistas.append(pista_de_mencion(mencion, bloques))
            continue
        verificada = mencion.model_copy(update={"evidencias": evidencias})
        if exigir_todas_las_citas and len(evidencias) != len(mencion.evidencias):
            degradadas.add(mencion.id)
            verificada = dejar_como_contexto(verificada)
        menciones.append(verificada)

    ids = {m.id for m in menciones}
    relaciones = []
    for relacion in propuesta.relaciones:
        if relacion.primera_id not in ids or relacion.segunda_id not in ids:
            errores.add(Codigo.RELACION_EXTREMO)
        elif relacion.primera_id == relacion.segunda_id:
            errores.add(Codigo.RELACION_REFLEXIVA)
        elif degradadas.intersection((relacion.primera_id, relacion.segunda_id)):
            relaciones.append(relacion.model_copy(update={"tipo": "incierta"}))
        else:
            relaciones.append(relacion)

    if not errores:
        return propuesta.model_copy(update={"menciones": menciones}) if isinstance(propuesta, PropuestaVariableTexto) else propuesta
    codigos = tuple(sorted(errores))
    desenlace = propuesta.desenlace_busqueda
    if not examinados:
        desenlace = "fallida"
    elif desenlace == "terminada":
        desenlace = "interrumpida"
    validada = propuesta.model_copy(update={
        "bloques_evaluados": completos, "bloques_parciales": parciales,
        "menciones": menciones, "relaciones": relaciones,
        "desenlace_busqueda": desenlace,
        "motivo_contextual": " ".join(MENSAJES[codigo] for codigo in codigos),
    })
    validada._pistas_revision = tuple(pistas)
    validada._diagnosticos = tuple(dict.fromkeys((*propuesta._diagnosticos, *codigos)))
    return validada
