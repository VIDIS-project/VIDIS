"""RCP-001: preparación local de valores REDCap y vista de revisión."""

import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from unicodedata import normalize, combining

from .config import CATEGORICOS, CampoRCP, diccionario_rcp, normalizar_etiqueta
from .contracts import documental as documental_contract
from .contracts import clinico as clinico_contract
from .contracts import preparacion as contract
from .evaluador_visibilidad import (
    ResultadoEvaluacion,
    ValorCampo,
    evaluar_condicion_v2_0,
    evaluar_regla_incorporacion_v2_0,
)


class SinCorrespondencia(ValueError):
    """El valor clínico carece de una regla aplicable."""


def _codigo(regla: CampoRCP, mencion: clinico_contract.Mencion | clinico_contract.PistaRevision) -> int:
    if not isinstance(mencion.valor, str):
        raise SinCorrespondencia("El candidato carece de correspondencia con una opción")
    clave = normalizar_etiqueta(mencion.valor)
    if mencion.polaridad == "negada":
        codigo = regla.negated_matches.get(clave)
        if codigo is None and regla.kind == "checkbox":
            codigo = regla.etiquetas_canonicas().get(clave)
    else:
        codigo = regla.matches.get(clave)
        if codigo is None:
            codigo = regla.etiquetas_canonicas().get(clave)
    if codigo is None:
        raise SinCorrespondencia("El candidato carece de correspondencia con una opción")
    validar_codigo(regla, codigo)
    if codigo in regla.absence_codes or (regla.absence is not None and codigo == regla.absence.code):
        raise ValueError("El código está reservado a la ausencia documental")
    return codigo


def validar_codigo(regla: CampoRCP, codigo: int) -> None:
    if type(codigo) is not int or str(codigo) not in regla.options:
        raise ValueError("La correspondencia usa un código ajeno al campo")


def _numero(regla: CampoRCP, mencion: clinico_contract.Mencion | clinico_contract.PistaRevision) -> int | float:
    texto = str(mencion.valor)
    if isinstance(mencion.valor, str) and not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", texto):
        raise ValueError("El candidato no tiene representación numérica admitida")
    try:
        numero = Decimal(texto)
    except InvalidOperation:
        raise ValueError("El candidato no es numérico") from None
    if not numero.is_finite():
        raise ValueError("El número debe ser finito")
    if regla.unit is not None and mencion.unidad != regla.unit:
        raise ValueError("La unidad del candidato no coincide con la definición")
    validar_numero(regla, numero)
    if numero == numero.to_integral_value():
        if numero and numero.adjusted() >= 4300:
            raise ValueError("El entero excede el límite de representación JSON del contrato")
        return int(numero)
    valor = float(numero)
    if Decimal(str(valor)) != numero:
        raise ValueError("La representación numérica perdería precisión")
    return valor


def validar_numero(regla: CampoRCP, numero: Decimal) -> None:
    if not numero.is_finite():
        raise ValueError("El número debe ser finito")
    if ((regla.minimum is not None and numero < Decimal(str(regla.minimum)))
            or (regla.maximum is not None and numero > Decimal(str(regla.maximum)))):
        raise ValueError("El número está fuera de los límites definidos")
    if regla.precision is not None and numero.as_tuple().exponent < -regla.precision:
        raise ValueError("El número excede la precisión definida")


def validar_texto(regla: CampoRCP, valor: object, *, solo_revision: bool = False) -> str:
    if not isinstance(valor, str):
        raise ValueError("El candidato no es de tipo texto")
    if solo_revision and not valor.strip():
        raise ValueError("El texto debe contener algún carácter no blanco.")
    if regla.max_length is None and not solo_revision:
        raise SinCorrespondencia("Falta el límite explícito de longitud del texto")
    if regla.max_length is not None and len(valor) > regla.max_length:
        raise ValueError("El texto excede la longitud máxima definida")
    return valor


def _fecha(mencion: clinico_contract.Mencion | clinico_contract.PistaRevision) -> str:
    valor = mencion.valor
    fecha = contract.fecha_dmy(valor)
    if not contract.fecha_coincide_con_hecho(fecha, mencion.fecha_hecho):
        raise SinCorrespondencia("El candidato no concuerda con la fecha del hecho o su precisión")
    return valor


def _validar_valor(regla: CampoRCP, mencion: clinico_contract.Mencion | clinico_contract.PistaRevision) -> str | int | float:
    if regla.kind in CATEGORICOS:
        return _codigo(regla, mencion)
    if regla.kind == "number":
        return _numero(regla, mencion)
    if regla.kind == "date_dmy":
        return _fecha(mencion)
    if regla.kind == "text":
        return validar_texto(regla, mencion.valor)
    raise SinCorrespondencia("Falta una regla de tratamiento para este tipo de campo")


def _origen(resultado: clinico_contract.ResultadoClinico,
            mencion: clinico_contract.Mencion | None = None) -> dict:
    return {"resultado_id": resultado.id, "mencion_id": mencion.id if mencion is not None else None}

def _texto_alcance(texto: str) -> str:
    return "".join(c for c in normalize("NFD", texto.casefold()) if not combining(c))


def proyectar_mencion_revisable(
    regla: CampoRCP,
    resultado: clinico_contract.ResultadoClinico,
    mencion_id: str,
) -> dict | None:
    """Proyecta un posible valor para revisión, nunca para incorporación."""

    if (resultado.evaluacion != "evaluada" or resultado.estado == "contradictorio"
            or (resultado.estado == "negacion_documentada" and regla.kind != "checkbox")
            or resultado.seleccion_temporal_pendiente):
        return None

    if resultado.variable_id != (regla.variable_id or regla.id):
        return None

    if not regla.rule_ref or regla.annotation:
        return None

    if (
        regla.temporal_scope is not None
        and regla.temporal_scope != resultado.ambito_temporal
    ):
        return None

    mencion = next(
        (m for m in resultado.menciones if m.id == mencion_id),
        None,
    )

    if mencion is None:
        return None

    if (
        mencion.sujeto != "paciente"
        or mencion.polaridad != "afirmada"
        or mencion.valor is None
        or not any("mencion" in e.aporta for e in mencion.evidencias)
    ):
        return None

    if any(relacion.tipo == "contradiccion" and mencion.id in (relacion.primera_id, relacion.segunda_id)
           for relacion in resultado.relaciones):
        return None

    temporalidad = _texto_alcance(mencion.temporalidad or "")
    citas = [_texto_alcance(e.fragmento) for e in mencion.evidencias if "mencion" in e.aporta]
    no_realizado = r"\b(?:planificad[oa]|previst[oa]|programad[oa]|prescrit[oa]|pendiente|propuest[oa]|futur[oa])\b"
    if "fuera de ambito" in temporalidad or re.search(no_realizado, temporalidad):
        return None
    alcance = _texto_alcance(regla.clinical_scope or "")
    tratamiento = isinstance(mencion.valor, str) and re.search(
        r"\b(?:quimioterapia|radioterapia|inmunoterapia|cirugia|hormonoterapia)\b", _texto_alcance(mencion.valor),
    )
    requiere_realizacion = tratamiento or re.search(r"efectivamente realizad|hecho realizad|tratamiento del tumor", alcance)
    if (regla.temporal_scope is not None or requiere_realizacion) and any(
        re.search(r"\b(?:antecedente|historico|historica)\b", texto) for texto in (temporalidad, *citas)
    ):
        return None
    if "tratamiento del tumor" in alcance and any(
        re.search(r"\b(?:otro tumor|otra neoplasia|segundo primario|tumor distinto)\b", cita)
        for cita in citas
    ):
        return None
    if requiere_realizacion:
        realizado = r"\b(?:recibio|recibido|administrad\w*|realizad\w*|completad\w*|se administro|se realizo)\b"
        if any(re.search(no_realizado, cita) or re.search(r"\bse (?:programo|prescribio|planifico)\b", cita)
               for cita in citas):
            return None
        if not any(re.search(realizado, cita) for cita in citas):
            return None
        if any(re.search(r"\b(?:(?:no|nunca) (?:se )?(?:recibio|administro|realizo|completo)"
                         r"|sin (?:recibir|administrar|realizar|completar))\b", cita) for cita in citas):
            return None

    try:
        valor = _validar_valor(regla, mencion)
    except ValueError:
        return None

    if regla.kind in CATEGORICOS:
        if valor in regla.absence_codes or (regla.absence and valor == regla.absence.code):
            return None
        for otra in resultado.menciones:
            if otra.sujeto != "paciente" or otra.polaridad != "negada":
                continue
            try:
                if _validar_valor(regla, otra) == valor:
                    return None
            except ValueError:
                continue

    sugerencia = {
        "valor": valor,
        "origen": _origen(resultado, mencion),
    }

    if regla.kind == "checkbox":
        sugerencia["estado_opcion"] = "marcada"

    return sugerencia

def _proyectar_pistas(regla: CampoRCP, resultado: clinico_contract.ResultadoClinico) -> list[dict]:
    if (resultado.evaluacion != "evaluada" or resultado.variable_id != (regla.variable_id or regla.id)
            or not regla.rule_ref or regla.annotation):
        return []
    sugerencias = []
    for pista in resultado.pistas_revision:
        if pista.sujeto in ("familiar", "otra_persona") or pista.polaridad == "negada":
            continue
        try:
            if regla.kind == "date_dmy":
                contract.fecha_dmy(pista.valor)
                valor = pista.valor
            elif regla.kind == "text" and regla.review_only:
                valor = validar_texto(regla, pista.valor, solo_revision=True)
            else:
                valor = _validar_valor(regla, pista)
        except ValueError:
            continue
        sugerencia = {
            "valor": valor,
            "origen": {"resultado_id": resultado.id, "mencion_id": pista.id},
            "bloques_revision": pista.bloques,
        }
        if regla.kind == "checkbox":
            sugerencia["estado_opcion"] = "marcada"
        sugerencias.append(sugerencia)
    return sugerencias


def obtener_sugerencias(
    regla: CampoRCP,
    resultado: clinico_contract.ResultadoClinico,
) -> list[dict]:
    sugerencias = []

    for mencion in resultado.menciones:
        sugerencia = proyectar_mencion_revisable(
            regla, resultado, mencion.id
        )

        if sugerencia is not None:
            sugerencias.append(sugerencia)

    return sugerencias + _proyectar_pistas(regla, resultado)

def sugerencias_para_campo(regla: CampoRCP, resultados: list[clinico_contract.ResultadoClinico],
                           valor_automatico, opciones: dict[str, str]) -> list[dict]:
    """La vista y la confirmación comparten la misma selección de sugerencias."""
    if len(resultados) != 1:
        return []
    sugerencias = obtener_sugerencias(regla, resultados[0])
    if valor_automatico is not None and regla.kind != "checkbox":
        sugerencias = [s for s in sugerencias if "bloques_revision" in s]
    if regla.kind == "checkbox":
        sugerencias = [s for s in sugerencias
                       if opciones.get(str(s["valor"]), "indeterminada") == "indeterminada"
                       or ("bloques_revision" in s and opciones.get(str(s["valor"])) == "no_marcada")]
    return sugerencias


def _validaciones_refs(regla: CampoRCP, piloto: bool) -> list[str]:
    if piloto and regla.kind in ("dropdown", "checkbox"):
        return [{"dropdown": "O5", "checkbox": "O9"}[regla.kind]]
    return [regla.kind] if regla.kind else []


def _incidencia(campo: dict, tipo: str, motivo: str) -> None:
    campo["incidencias"].append({"tipo": tipo, "motivo": motivo})


def _limitaciones_documentales(entrada: documental_contract.EntregaDocumental) -> list[tuple[str | None, str]]:
    limitaciones = []
    for incidencia in entrada.incidencias:
        ref = incidencia.referencia
        ubicacion = ""
        if isinstance(ref, documental_contract.ReferenciaBloqueTexto):
            ubicacion = f" ({ref.bloque_id})"
        elif ref is not None:
            partes = [ref.documento_id]
            if ref.pagina is not None:
                partes.append(f"p{ref.pagina}")
            partes.extend(parte for parte in (ref.elemento_id, ref.region) if parte is not None)
            ubicacion = f" ({'/'.join(partes)})"
        limitaciones.append((ref.bloque_id if isinstance(ref, documental_contract.ReferenciaBloqueTexto)
                             else ref.documento_id if ref else None,
                             f"DOC-001{ubicacion}: {incidencia.motivo}. {incidencia.efecto}"))

    estados = {"recuperacion_limitada": "Recuperación limitada", "sin_texto_recuperado": "Sin texto recuperado",
               "error_de_procesamiento": "Error de procesamiento"}
    for doc in getattr(entrada, "documentos", ()):
        if doc.estado_validacion == "rechazado":
            limitaciones.append((doc.id, f"DOC-001 ({doc.id}): Documento rechazado"))
        elif not doc.paginas or (doc.numero_paginas is not None and doc.numero_paginas != len(doc.paginas)):
            limitaciones.append((doc.id, f"DOC-001 ({doc.id}): Cobertura de páginas incompleta"))
        for pagina in doc.paginas:
            if pagina.estado in estados:
                limitaciones.append((doc.id, f"DOC-001 ({doc.id}/p{pagina.numero}): {estados[pagina.estado]}"))

    if not limitaciones and entrada.estado_global == "procesado_con_incidencias":
        limitaciones.append((None, "DOC-001: Procesamiento con incidencias sin localización"))
    return limitaciones


def _propagar_cobertura(campo: dict, resultados: list[clinico_contract.ResultadoClinico],
                       documentales: list[tuple[str | None, str]],
                       documentos_evaluables: set[str]) -> None:
    motivos = {}
    for resultado in resultados:
        cobertura = resultado.cobertura
        # La pertenencia documental acota el aviso, sin atribuir pertinencia a su texto libre.
        evaluados = set(clinico_contract.referencias_evaluadas(cobertura))
        alcance = evaluados | {
            ref.bloque_id if isinstance(ref, documental_contract.ReferenciaBloqueTexto) else ref.documento_id
            for i in cobertura.incidencias if (ref := i.referencia) is not None
        }
        ausencia = resultado.estado == "no_encontrado"
        for documento_id, motivo in documentales:
            if ausencia or documento_id is None or documento_id in alcance or not evaluados:
                motivos[motivo] = None
        if cobertura.desenlace_busqueda not in (None, "terminada"):
            motivos[f"CLI-001: Búsqueda {cobertura.desenlace_busqueda}"] = None
        if sin_contenido := evaluados - documentos_evaluables:
            documentos = ", ".join(sorted(sin_contenido))
            motivos[f"CLI-001: Documentos declarados sin contenido evaluable ({documentos})"] = None

    if motivos and campo["estado_preparacion"] == "sin_dato":
        campo["estado_preparacion"] = "pendiente"
    for motivo in motivos:
        _incidencia(campo, "trazabilidad", motivo)
    if campo["estado_preparacion"] == "validado":
        for resultado in resultados:
            if resultado.motivo:
                _incidencia(campo, "revision", resultado.motivo)


def _preparar_ausencia(campo: dict, regla: CampoRCP, resultado: clinico_contract.ResultadoClinico,
                       ambito_aplicable: bool, piloto: bool, documentos_evaluables: set[str],
                       limitacion_documental: bool) -> None:
    cobertura = resultado.cobertura
    if regla.absence is not None and obtener_sugerencias(regla, resultado):
        _incidencia(campo, "revision", "Hay una sugerencia por revisar antes de codificar la ausencia")
        return
    if not piloto:
        campo["origenes"] = [_origen(resultado)]
    if (resultado.seleccion_temporal_pendiente or cobertura.desenlace_busqueda != "terminada"
            or not clinico_contract.referencias_evaluadas(cobertura)
            or not documentos_evaluables.issuperset(clinico_contract.referencias_evaluadas(cobertura))
            or cobertura.incidencias):
        _incidencia(campo, "revision", "La cobertura es insuficiente para codificar la ausencia")
        return
    campo["estado_preparacion"] = "sin_dato"
    if regla.absence is None or not ambito_aplicable:
        return
    if limitacion_documental:
        campo["estado_preparacion"] = "pendiente"
        _incidencia(campo, "revision", "DOC-001 registra una limitación cuya pertinencia no se puede descartar")
        return
    if (regla.kind not in ("radio", "dropdown") or str(regla.absence.code) not in regla.options
            or regla.absence.code not in regla.absence_codes):
        campo["estado_preparacion"] = "incompatible"
        _incidencia(campo, "validacion", "El diccionario no admite ese código para ausencia en el campo")
        return
    if regla.absence.code in regla.matches.values() or regla.absence.code in regla.negated_matches.values():
        campo["estado_preparacion"] = "incompatible"
        _incidencia(campo, "validacion", "El código de ausencia ya se usa para una mención afirmada o negada")
        return
    campo.pop("motivo_sin_correspondencia", None)
    campo.update(estado_preparacion="validado", valor_preparado=regla.absence.code,
                 correspondencia_ref=regla.absence.rule_ref, origenes=[_origen(resultado)])


def _opciones_indeterminadas(regla: CampoRCP) -> dict[int, dict]:
    if regla.kind != "checkbox":
        return {}
    return {int(codigo): {"codigo": int(codigo), "nombre": f"{regla.id}___{codigo}",
                         "estado": "indeterminada"} for codigo in regla.options}


def _preparar_opciones(campo: dict, regla: CampoRCP, resultado: clinico_contract.ResultadoClinico,
                       candidatos: list[clinico_contract.Mencion], opciones: dict[int, dict]) -> None:
    asignaciones: dict[int, list[clinico_contract.Mencion]] = defaultdict(list)
    sin_correspondencia = False
    for mencion in candidatos:
        try:
            asignaciones[_codigo(regla, mencion)].append(mencion)
        except SinCorrespondencia:
            sin_correspondencia = True
    if sin_correspondencia:
        _incidencia(campo, "correspondencia", "Hay candidatos sin correspondencia con una opción")
    if not asignaciones:
        raise SinCorrespondencia("No hay opciones con respaldo y correspondencia")
    if any(len({m.polaridad for m in menciones}) > 1 for menciones in asignaciones.values()):
        raise SinCorrespondencia("Una opción tiene menciones afirmadas y negadas que requieren revisión")

    marcadas = []
    origenes = []
    for codigo, menciones in asignaciones.items():
        afirmada = menciones[0].polaridad == "afirmada"
        origenes_opcion = [_origen(resultado, mencion) for mencion in menciones]
        opciones[codigo].update(estado="marcada" if afirmada else "no_marcada",
                               correspondencia_ref=regla.rule_ref, origenes=origenes_opcion)
        origenes.extend(origenes_opcion)
        if afirmada:
            marcadas.append(codigo)
    campo.update(estado_preparacion="validado", valor_preparado=sorted(marcadas), origenes=origenes)


def _preparar_campo(regla: CampoRCP, resultados: list[clinico_contract.ResultadoClinico],
                    referencia: str, piloto: bool, documentos_evaluables: set[str],
                    limitacion_documental: bool) -> dict:
    opciones = _opciones_indeterminadas(regla)
    campo = {
        "campo_id": regla.id,
        "tipo_campo": regla.kind,
        "estado_preparacion": "pendiente",
        "diccionario_ref": referencia,
        "origenes": [],
        "validaciones_refs": _validaciones_refs(regla, piloto),
        "incidencias": [],
        "opciones": list(opciones.values()),
        "incorporacion": {"estado": "pendiente", "regla_adicional": "ausente",
                         "motivo": "La incorporación a REDCap requiere una regla acordada"},
    }
    if regla.rule_ref:
        campo["correspondencia_ref"] = regla.rule_ref
    else:
        campo["motivo_sin_correspondencia"] = "Falta una correspondencia explícita"

    if regla.kind is None or (regla.kind in CATEGORICOS and not regla.options):
        _incidencia(campo, "definicion", "Falta el tipo o el conjunto de opciones del campo")
        return campo
    if regla.kind in ("calc", "descriptive"):
        campo["estado_preparacion"] = "no_es_campo_de_entrada"
        _incidencia(campo, "definicion", "El tipo de campo no admite asignación")
        return campo
    if regla.annotation:
        anotacion = "@CALCTEXT" if "@CALCTEXT" in regla.annotation.upper() else "anotación del campo"
        _incidencia(campo, "definicion", f"Falta una regla de tratamiento para {anotacion}")
        return campo
    if len(resultados) != 1:
        motivo = "Hay varios resultados para la variable" if resultados else "Falta el resultado clínico asociado"
        _incidencia(campo, "correspondencia", motivo)
        campo["origenes"] = [_origen(resultado) for resultado in resultados]
        return campo

    resultado, = resultados
    campo["origenes"] = [_origen(resultado, m) for m in resultado.menciones] or [_origen(resultado)]
    ambito_aplicable = regla.temporal_scope is None or regla.temporal_scope == resultado.ambito_temporal
    if regla.review_only:
        _incidencia(campo, "revision", "La preparación de destino está pendiente por configuración.")
        return campo
    if resultado.estado == "no_encontrado":
        _preparar_ausencia(campo, regla, resultado, ambito_aplicable, piloto, documentos_evaluables,
                          limitacion_documental)
        return campo
    if resultado.estado not in ("respaldado", "negacion_documentada") or resultado.seleccion_temporal_pendiente:
        if (piloto and resultado.estado == "ambiguo_o_insuficiente" and not resultado.seleccion_temporal_pendiente
                and resultado.cobertura.desenlace_busqueda in (None, "terminada")):
            campo["estado_preparacion"] = "sin_dato"
        else:
            campo["origenes"] = campo["origenes"] or [_origen(resultado)]
            _incidencia(campo, "revision", resultado.motivo or "El resultado requiere revisión")
        return campo
    if not regla.rule_ref or not ambito_aplicable:
        _incidencia(campo, "correspondencia", "Falta una correspondencia aplicable al ámbito clínico")
        return campo

    if resultado.estado == "negacion_documentada":
        polaridades = ("negada",)
    elif regla.kind == "checkbox":
        polaridades = ("afirmada", "negada")
    else:
        polaridades = ("afirmada",)
    candidatos = [m for m in resultado.menciones if m.rol == "candidato" and m.sujeto == "paciente"
                  and m.polaridad in polaridades]
    try:
        if not candidatos or (resultado.estado == "negacion_documentada" and regla.kind not in CATEGORICOS):
            raise SinCorrespondencia("Falta un candidato aplicable al campo")
        if regla.kind == "checkbox":
            _preparar_opciones(campo, regla, resultado, candidatos, opciones)
            return campo
        valores = {_validar_valor(regla, m) for m in candidatos}
        if len(valores) != 1:
            raise SinCorrespondencia("Los candidatos requieren revisión antes de preparar un valor")
    except SinCorrespondencia as error:
        _incidencia(campo, "correspondencia", str(error))
    except ValueError as error:
        campo["estado_preparacion"] = "incompatible"
        _incidencia(campo, "validacion", str(error))
    else:
        campo.update(estado_preparacion="validado", valor_preparado=valores.pop(),
                     origenes=[_origen(resultado, m) for m in candidatos])
    return campo


def _dependencia(tipo: str, referencia: str, evaluacion: ResultadoEvaluacion) -> dict:
    estado = evaluacion.estado.value
    return {
        "tipo": tipo,
        "regla_ref": referencia,
        "expresion": evaluacion.expresion_original,
        "estado": estado,
        "motivo": evaluacion.motivo,
        "valores_usados": evaluacion.valores_usados,
        "aplicabilidad": contract.APLICABILIDAD_VISIBILIDAD[estado] if tipo == "visibilidad" else None,
    }


def _evaluar_dependencias(campo: dict, regla: CampoRCP, valores: dict[str, ValorCampo]) -> dict | None:
    campo["dependencias"] = dependencias = []
    visibilidad = None
    if regla.visibility is not None:
        resultado = evaluar_condicion_v2_0(regla.visibility, valores)
        visibilidad = _dependencia("visibilidad", regla.visibility_ref or regla.visibility or regla.id, resultado)
        dependencias.append(visibilidad)

    incorporacion = regla.incorporation
    parcial = any(opcion["estado"] == "indeterminada" for opcion in campo["opciones"])
    if incorporacion is None:
        if parcial:
            campo["incorporacion"]["motivo"] = "Selección parcial: las demás opciones permanecen indeterminadas"
        return visibilidad

    if incorporacion.additional_rule == "no_aplica":
        estado_regla = "cumplida"
        motivo = "La configuración declara que no aplica una regla adicional"
    else:
        evaluacion = evaluar_regla_incorporacion_v2_0(incorporacion.expression, valores)
        dependencia = _dependencia("incorporacion", incorporacion.rule_ref, evaluacion)
        dependencias.append(dependencia)
        estado_regla = dependencia["estado"]
        motivo = dependencia["motivo"]
    campo["admite_incorporacion_parcial"] = incorporacion.allow_partial
    decision, impedimento = estado_incorporacion(
        estado_regla, campo["estado_preparacion"] == "validado", parcial, incorporacion.allow_partial,
    )
    if impedimento is not None:
        motivo = impedimento
    campo["incorporacion"] = {"estado": decision, "motivo": motivo, "regla_ref": incorporacion.rule_ref,
                             "regla_adicional": incorporacion.additional_rule}
    return visibilidad


def estado_incorporacion(estado_regla: str, validado: bool, parcial: bool,
                         admite_parcial: bool) -> tuple[str, str | None]:
    if estado_regla == "incumplida":
        return "excluida", None
    if estado_regla != "cumplida":
        return "pendiente", None
    if not validado:
        return "pendiente", "El campo carece de valor validado"
    if parcial and not admite_parcial:
        return "pendiente", "Falta una autorización expresa para incorporar una selección parcial"
    return "proponible", None


def _campo_v1(campo: dict) -> dict:
    """Proyecta el resultado al formato estricto del paquete local del piloto."""
    compatible = {k: v for k, v in campo.items() if k in contract.ResultadoCampo.model_fields}
    compatible["incorporacion"] = {k: v for k, v in campo["incorporacion"].items() if k != "regla_adicional"}
    return compatible


def evidencia_revision(evidencia, archivos: dict[str, str]) -> dict:
    referencia = evidencia.referencia
    if isinstance(referencia, documental_contract.IntervaloTexto):
        return {**referencia.model_dump(), "fragmento": evidencia.fragmento}
    return {"documento_id": referencia.documento_id, "archivo": archivos[referencia.documento_id],
            "pagina": referencia.pagina, "bloque_id": referencia.elemento_id, "fragmento": evidencia.fragmento}


def _vista_revision(campo: dict, resultados: list[clinico_contract.ResultadoClinico],
                    archivos: dict[str, str], visibilidad: str, piloto: bool) -> dict:
    resultado = resultados[0] if len(resultados) == 1 else None
    motivo = resultado.motivo if resultado is not None else "Falta un único resultado clínico asociado"
    if campo["incidencias"]:
        primera = campo["incidencias"][0]
        if not piloto or (campo["estado_preparacion"] == "pendiente"
                          and (primera["tipo"] != "trazabilidad" or not motivo)):
            motivo = primera["motivo"]
    vista = {
        "campo_id": campo["campo_id"],
        "valor": campo.get("valor_preparado"),
        "estado_clinico": resultado.estado if resultado else None,
        "estado_preparacion": campo["estado_preparacion"],
        "incorporacion": campo["incorporacion"]["estado"],
        "motivo": motivo,
        "evidencias": [
            evidencia_revision(e, archivos)
            for resultado_clinico in resultados for mencion in resultado_clinico.menciones for e in mencion.evidencias
        ],
        "visibilidad": visibilidad,
    }
    if campo["tipo_campo"] == "checkbox":
        vista["opciones"] = {str(opcion["codigo"]): opcion["estado"] for opcion in campo["opciones"]}
    return vista


def motivo_omision_literal(valor: str, antecedente: str | None) -> str | None:
    if antecedente is None:
        return "El antecedente de la comparación no tiene un valor utilizable."
    if antecedente == valor:
        return "Se omite el valor por duplicidad literal con el antecedente."
    return None


def _omitir_textos_duplicados(campos: list[dict], reglas: list[CampoRCP]) -> None:
    por_id = {campo["campo_id"]: campo for campo in campos}
    for campo, regla in zip(campos, reglas, strict=True):
        if regla.omit_if_equal_to is None or campo["estado_preparacion"] != "validado":
            continue
        antecedente = por_id.get(regla.omit_if_equal_to, {})
        previo = antecedente.get("valor_preparado")
        motivo = motivo_omision_literal(campo["valor_preparado"], previo)
        if motivo is None:
            continue
        campo.pop("valor_preparado")
        campo["estado_preparacion"] = "pendiente" if previo is None else "sin_dato"
        if previo is not None:
            campo["origenes"] += antecedente["origenes"]
        _incidencia(campo, "dependencia", motivo)


def preparar(entrada: documental_contract.EntregaDocumental, clinica: clinico_contract.SalidaClinica,
            configuracion: dict, *, field_ids: frozenset[str] | None = None,
            ) -> tuple[contract.EntregaPreparacion, list[dict]]:
    clinico_contract.comprobar_integridad(clinica, entrada)

    diccionario = diccionario_rcp(configuracion, field_ids=field_ids)
    piloto = configuracion.get("version", 1) == 1
    reglas = [regla for regla in diccionario.fields if field_ids is None or regla.id in field_ids]
    por_variable: dict[str, list[clinico_contract.ResultadoClinico]] = defaultdict(list)
    for resultado in clinica.resultados:
        por_variable[resultado.variable_id].append(resultado)
    resultados = [por_variable.get(regla.variable_id, []) for regla in reglas]
    es_texto = isinstance(entrada, documental_contract.EntradaTexto)
    documentos_evaluables = {bloque.id for bloque in entrada.bloques} if es_texto else {
        doc.id for doc in entrada.documentos if doc.estado_validacion == "admitido" and any(
            pagina.estado in ("contenido_disponible", "recuperacion_limitada")
            and any(elemento.contenido.strip() for elemento in pagina.elementos) for pagina in doc.paginas
        )
    }
    limitaciones = _limitaciones_documentales(entrada)
    campos = [_preparar_campo(regla, asociados, diccionario.dictionary_ref, piloto, documentos_evaluables,
                              bool(limitaciones))
              for regla, asociados in zip(reglas, resultados, strict=True)]
    for campo, asociados in zip(campos, resultados, strict=True):
        _propagar_cobertura(campo, asociados, limitaciones, documentos_evaluables)
    _omitir_textos_duplicados(campos, reglas)
    valores = {} if piloto else {
        campo["campo_id"]: contract.valor_evaluable(
            campo["campo_id"], campo["tipo_campo"], campo.get("valor_preparado"),
            ((opcion["codigo"], opcion["estado"]) for opcion in campo["opciones"]),
        )
        for campo in campos if campo["tipo_campo"] is not None
    }

    revision = []
    campos_salida = []
    archivos = {} if es_texto else {doc.id: doc.nombre_archivo for doc in entrada.documentos}
    originales = {campo["id"]: campo for campo in configuracion["fields"]}
    for campo, regla, asociados in zip(campos, reglas, resultados, strict=True):
        visibilidad = None if piloto else _evaluar_dependencias(campo, regla, valores)
        descripcion = "Sin condición de visibilidad definida"
        if visibilidad:
            descripcion = f"{visibilidad['estado']}: {visibilidad['motivo']}"
        elif piloto:
            descripcion = originales[regla.id].get("visibility") or descripcion
        if piloto and campo["opciones"] and any(o["estado"] == "indeterminada" for o in campo["opciones"]):
            campo["incorporacion"]["motivo"] = "Selección parcial: las demás opciones permanecen indeterminadas"
        salida_campo = _campo_v1(campo) if piloto else campo
        revision.append(_vista_revision({**campo, "incorporacion": salida_campo["incorporacion"]},
                                       asociados, archivos, descripcion, piloto))
        campos_salida.append(salida_campo)

    version = ("1.1" if piloto else "2.1") if es_texto else ("1" if piloto else "2.0")
    if isinstance(entrada, documental_contract.EntradaColeccion):
        version = "1.2" if piloto else "2.2"
    elif isinstance(clinica, clinico_contract.SalidaClinicaTextoAsistida):
        version = "1.3" if piloto else "2.3"
    salida = contract.deserializar_datos(
        {"version_esquema": version, "clinica": clinica, "campos": campos_salida}, clinica,
    )
    return salida, revision


def verificar_preparacion(salida: object, entrada: documental_contract.EntregaDocumental,
                          clinica: clinico_contract.SalidaClinica, configuracion: dict, *,
                          field_ids: frozenset[str] | None = None) -> contract.EntregaPreparacion:
    """Lee una entrega y devuelve la preparación reconstruida con sus fuentes y reglas efectivas."""
    leida = (contract.deserializar_json(salida, clinica) if isinstance(salida, str)
             else contract.deserializar_datos(salida, clinica))
    entrada = documental_contract.desde_datos(entrada.model_dump())
    esperada, _ = preparar(entrada, clinica, configuracion, field_ids=field_ids)
    if leida != esperada:
        raise contract.ErrorIntegridad(("campos",), "la preparación no coincide con la configuración efectiva")
    return esperada
