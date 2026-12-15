"""CLI-001: valida las propuestas del motor y construye la entrega clínica."""

from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path

from pydantic import ValidationError

from .contracts import clinico as contract
from .contracts.documental import EntradaColeccion, EntradaTexto, EntregaDocumental
from .contracts.integridad_clinica import ErrorIntegridad
from .definiciones_lote import DefinicionesIncompatibles, componer_definiciones
from .diagnosticos import Codigo
from .motor_extraccion import (
    Definicion, EntradaMotor, MotorExtraccion, PropuestaVariable, PropuestaVariableTexto, bloques_evaluables,
)
from .reglas_piloto import MotorReglasPiloto
from .validacion_efectos_qt import comprobar_episodios
from .validacion_propuesta import (
    clave_bloque as _clave, pista_de_mencion, propuesta_fallida, validar_bloques,
)
from .validacion_respaldo_diagnosticos import comprobar_respaldo_diagnosticos, requiere_respaldo_diagnostico
from .validacion_respaldo_tratamientos import comprobar_respaldo


class ErrorLoteClinico(ErrorIntegridad):
    """La selección y las identidades de las propuestas son incompatibles."""


def _cobertura_documental(entrada, variable, evaluados, bloques) -> tuple[bool, list[str]]:
    if isinstance(entrada, EntradaTexto):
        return bool(entrada.incidencias), []
    exclusiones = []
    paginas_con_exclusiones = set()
    lectura_limitada = False
    for incidencia in entrada.incidencias:
        ref = incidencia.referencia
        if ref is not None and ref.region is not None and _clave(ref) in evaluados:
            etiqueta = bloques[_clave(ref)]
            if etiqueta in variable.etiquetas_ajenas:
                paginas_con_exclusiones.add((ref.documento_id, ref.pagina))
                localizacion = f"{ref.documento_id}/p{ref.pagina}/{ref.elemento_id}/{ref.region}"
                exclusiones.append(f"Región no evaluada ajena a la variable ({localizacion}, «{etiqueta}»)")
                continue
        lectura_limitada = True

    for documento in entrada.documentos:
        if (documento.estado_validacion != "admitido" or not documento.paginas
                or (documento.numero_paginas is not None
                    and documento.numero_paginas != len(documento.paginas))):
            lectura_limitada = True
        for pagina in documento.paginas:
            if pagina.estado == "contenido_disponible":
                continue
            if (pagina.estado != "recuperacion_limitada"
                    or (documento.id, pagina.numero) not in paginas_con_exclusiones):
                lectura_limitada = True
    return lectura_limitada, exclusiones


def _estado(
    variable: Definicion, propuesta: PropuestaVariable, cobertura_limitada: bool,
) -> tuple[contract.EstadoClinico, str | None]:
    if propuesta.motivo_contextual and propuesta.motivo_contextual.strip():
        return "ambiguo_o_insuficiente", propuesta.motivo_contextual

    candidatos = [m for m in propuesta.menciones
                  if m.rol == "candidato" and m.sujeto == "paciente"]
    ids = {m.id for m in candidatos}
    if any(r.tipo == "contradiccion" and r.primera_id in ids and r.segunda_id in ids
           for r in propuesta.relaciones):
        return "contradictorio", "Hay menciones discrepantes en el ámbito evaluado"

    if candidatos and not (cobertura_limitada and variable.requiere_cobertura_completa):
        if any(m.polaridad in ("afirmada", "sospechada")
               and (m.valor is not None or not variable.exige_valor) for m in candidatos):
            return "respaldado", None
        if all(m.polaridad == "negada" for m in candidatos):
            return "negacion_documentada", None

    if cobertura_limitada or propuesta._pistas_revision:
        return "ambiguo_o_insuficiente", "Hay propuestas pendientes de comprobación documental" if not cobertura_limitada else None
    if any(m.rol == "candidato" for m in propuesta.menciones):
        return "ambiguo_o_insuficiente", "Las menciones no determinan el dato"
    return "no_encontrado", "Sin mención aplicable en los bloques evaluados"


def _resultado(entrada, variable, propuesta, bloques, indice):
    datos = dict(id=f"C{indice}", variable_id=variable.id, definicion_ref=variable.referencia,
                 ambito_temporal=variable.ambito_temporal)
    es_texto = isinstance(entrada, EntradaTexto)
    modelo = contract.ResultadoClinicoTexto if es_texto else contract.ResultadoClinico
    if propuesta is None:
        cobertura = (contract.CoberturaTexto(bloques_evaluados=[], bloques_parciales=[], incidencias=entrada.incidencias)
                     if es_texto else contract.Cobertura(documentos_evaluados=[], incidencias=entrada.incidencias))
        return modelo(
            **datos, estado="ambiguo_o_insuficiente", motivo="La entrada no tiene contenido utilizable",
            cobertura=cobertura,
        )

    evaluados = {_clave(ref) for ref in propuesta.bloques_evaluados}
    parciales = {_clave(ref) for ref in propuesta.bloques_parciales}
    examinados = evaluados | parciales
    limitaciones = []
    if propuesta.desenlace_busqueda != "terminada":
        limitaciones.append(f"Búsqueda {propuesta.desenlace_busqueda}")
    for mensaje, incompletos in (
        ("Bloques no evaluados", bloques.keys() - examinados),
        ("Bloques evaluados parcialmente", parciales),
    ):
        if incompletos:
            ubicaciones = ", ".join(b if es_texto else f"{d}/p{p}/{b}" for d, p, b in bloques
                                    if (d, p, b) in incompletos)
            limitaciones.append(f"{mensaje} ({ubicaciones})")
    lectura_limitada, exclusiones = _cobertura_documental(entrada, variable, evaluados, bloques)
    if lectura_limitada:
        limitaciones.append("La lectura limitada deja contenido de relevancia sin determinar")

    estado, motivo = _estado(variable, propuesta, bool(limitaciones))
    if motivo:
        limitaciones.insert(0, motivo)
    documentos_evaluados = {d for d, _, _ in examinados}
    if es_texto:
        if propuesta._asistida and propuesta._pistas_revision:
            modelo = contract.ResultadoClinicoTextoAsistido
        tipo_cobertura = (contract.CoberturaTextoAsistida if modelo is contract.ResultadoClinicoTextoAsistido
                          else contract.CoberturaTexto)
        cobertura = tipo_cobertura(
            desenlace_busqueda=propuesta.desenlace_busqueda, incidencias=entrada.incidencias,
            bloques_evaluados=propuesta.bloques_evaluados, bloques_parciales=propuesta.bloques_parciales,
        )
        menciones = [contract.MencionTexto.model_validate(m.model_dump()) for m in propuesta.menciones]
    else:
        cobertura = contract.Cobertura(
            desenlace_busqueda=propuesta.desenlace_busqueda, incidencias=entrada.incidencias,
            documentos_evaluados=[doc.id for doc in entrada.documentos if doc.id in documentos_evaluados],
        )
        menciones = propuesta.menciones
    return modelo(
        **datos, estado=estado, motivo=". ".join(limitaciones + exclusiones) or None,
        menciones=menciones, relaciones=propuesta.relaciones,
        pistas_revision=list(propuesta._pistas_revision),
        seleccion_temporal_pendiente=propuesta.seleccion_temporal_pendiente,
        cobertura=cobertura,
    )


def _preservar_propuestas_degradadas(original, validada, bloques):
    if not original._recuperar_pistas:
        return
    menciones = {m.id: m for m in validada.menciones}
    pistas = list(validada._pistas_revision)
    ids = set(menciones) | {p.id for p in pistas}
    contradichas = {id_ for relacion in validada.relaciones if relacion.tipo == "contradiccion"
                   for id_ in (relacion.primera_id, relacion.segunda_id)}
    for mencion in original.menciones:
        vigente = menciones.get(mencion.id)
        valor_descartado = vigente is None or vigente.valor is None
        seleccion_incierta = mencion.rol == "candidato" and (
            validada.seleccion_temporal_pendiente or mencion.id in contradichas
            or mencion.sujeto == "no_determinado" or mencion.polaridad in ("sospechada", "indeterminada")
        )
        if mencion.valor is None or not (valor_descartado or seleccion_incierta):
            continue
        identificador = f"revision-{mencion.id}"
        while identificador in ids:
            identificador = f"revision-{identificador}"
        ids.add(identificador)
        pistas.append(pista_de_mencion(mencion, bloques, identificador=identificador))
    validada._pistas_revision = tuple(pistas)


def extraer_con_motor(
    entrada: EntregaDocumental, variables: tuple[Definicion, ...], motor: MotorExtraccion,
    *, origen_pdf: tuple[Path, ...] = (), huella_catalogo: str | None = None,
    experimental: bool = False,
    diagnosticar: Callable[[int, Codigo], None] | None = None,
) -> contract.SalidaClinica:
    """Ejecuta un motor sobre una selección clínica y valida su entrega 1.1."""
    if entrada.estado_global == "entrada_no_admitida":
        raise ErrorIntegridad(("estado_global",), "entrada documental no admitida")
    bloques = {(doc, pagina, bloque.id): bloque.contenido
               for doc, pagina, bloque in bloques_evaluables(entrada)}
    propuestas = {}
    if variables and bloques and entrada.estado_global != "sin_contenido_utilizable":
        # Las citas y la cobertura se verifican sobre la entrada anterior a la llamada.
        solicitud = EntradaMotor(entrada.model_copy(deep=True), deepcopy(variables), origen_pdf, huella_catalogo)
        for datos in motor.extraer(solicitud):
            variable_id = (datos.variable_id if isinstance(datos, PropuestaVariable)
                           else datos.get("variable_id") if isinstance(datos, Mapping) else None)
            if not isinstance(variable_id, str) or variable_id in propuestas:
                raise ErrorLoteClinico(("variable_id",), "identidad de propuesta inválida o duplicada")
            propuestas[variable_id] = datos
        if propuestas.keys() != {variable.id for variable in variables}:
            raise ErrorLoteClinico(("variable_id",), "las propuestas no corresponden a la selección")

    if isinstance(entrada, EntradaColeccion):
        resultados = []
        for indice, variable in enumerate(variables, 1):
            propuesta = propuestas.get(variable.id)
            if propuesta is not None and not isinstance(propuesta, PropuestaVariable):
                raise ErrorLoteClinico(("resultados",), "propuesta de colección incompatible")
            if diagnosticar and propuesta:
                for codigo in propuesta._diagnosticos:
                    diagnosticar(indice, codigo)
            resultados.append(contract.ResultadoColeccion(
                id=f"C{indice}", variable_id=variable.id, definicion_ref=variable.referencia,
                estado="ambiguo_o_insuficiente",
                motivo=propuesta.motivo_contextual if propuesta and propuesta.motivo_contextual
                else "Cobertura no acreditada",
                cobertura=contract.CoberturaColeccion(
                    bloques_enviados=list(propuesta._bloques_enviados) if propuesta else [],
                    incidencias=entrada.incidencias,
                    desenlace_busqueda=propuesta.desenlace_busqueda if propuesta else "fallida",
                ),
                pistas_revision=list(propuesta._pistas_revision) if propuesta else [],
            ).model_dump())
        return contract.desde_datos({
            "esquema": "CLI-001", "version_esquema": "1.3", "modalidad": "coleccion",
            "entrada_documental_id": entrada.id, "resultados": resultados,
        }, entrada)

    es_texto = isinstance(entrada, EntradaTexto)
    modelo = PropuestaVariableTexto if es_texto else PropuestaVariable
    meta = {"esquema": "CLI-001", "version_esquema": "1.2", "modalidad": "texto_pegado"} if es_texto else {}
    resultados = []
    for indice, variable in enumerate(variables, start=1):
        if not propuestas:
            resultados.append(_resultado(entrada, variable, None, bloques, indice))
            continue
        datos = propuestas[variable.id]
        try:
            if isinstance(datos, PropuestaVariable):
                propuesta = modelo.model_validate(datos.model_dump(exclude_unset=es_texto))
                propuesta._diagnosticos = datos._diagnosticos
                propuesta._pistas_revision = datos._pistas_revision
                propuesta._recuperar_pistas = datos._recuperar_pistas
                propuesta._asistida = datos._asistida
            else:
                propuesta = modelo.model_validate(datos)
        except ValidationError:
            propuesta = propuesta_fallida(variable.id, Codigo.FORMATO)
        try:
            if not propuesta._asistida:
                propuesta = validar_bloques(
                    propuesta, bloques, exigir_todas_las_citas=requiere_respaldo_diagnostico(variable),
                )
                original = propuesta
                propuesta = comprobar_episodios(variable, propuesta, bloques)
                if experimental or es_texto:
                    propuesta = comprobar_respaldo(variable, propuesta, bloques)
                _preservar_propuestas_degradadas(original, propuesta, bloques)
                propuesta = comprobar_respaldo_diagnosticos(variable, propuesta, bloques)
            resultado = _resultado(entrada, variable, propuesta, bloques, indice)
            meta_resultado = ({**meta, "version_esquema": "1.4"}
                              if isinstance(resultado, contract.ResultadoClinicoTextoAsistido) else meta)
            contract.desde_datos({
                **meta_resultado, "entrada_documental_id": entrada.id, "resultados": [resultado.model_dump()],
            }, entrada)
        except (ErrorIntegridad, ValidationError):
            previo = propuesta._diagnosticos
            propuesta = propuesta_fallida(variable.id, Codigo.INTEGRIDAD)
            propuesta._diagnosticos = (*previo, Codigo.INTEGRIDAD)
            resultado = _resultado(entrada, variable, propuesta, bloques, indice)
        if diagnosticar:
            for codigo in propuesta._diagnosticos:
                diagnosticar(indice, codigo)
        resultados.append(resultado)

    if any(isinstance(r, contract.ResultadoClinicoTextoAsistido) for r in resultados):
        meta["version_esquema"] = "1.4"
    return contract.desde_datos({
        **meta, "entrada_documental_id": entrada.id, "resultados": [r.model_dump() for r in resultados],
    }, entrada)


def extraer(
    entrada: EntregaDocumental, configuracion: dict, *, motor: MotorExtraccion | None = None,
    origen_pdf: tuple[Path, ...] = (), field_ids: frozenset[str] | None = None,
    diagnosticar: Callable[[int, Codigo], None] | None = None,
) -> contract.SalidaClinica:
    if "clinical" in configuracion:
        if motor is None and field_ids != frozenset():
            raise ValueError("Los lotes experimentales requieren un motor compatible")
        return extraer_con_motor(
            entrada, definiciones_lote(configuracion, field_ids), motor,
            origen_pdf=origen_pdf, diagnosticar=diagnosticar, experimental=True,
        )
    variables = tuple(
        Definicion(campo["id"], campo["rule_ref"], {
            clave: campo[clave]
            for clave in ("kind", "prefix", "context_prefix", "clinical_scope", "matches", "options",
                          "negated_matches", "absence_codes", "absence")
            if clave in campo
        })
        for campo in configuracion["fields"]
        if field_ids is None or campo["id"] in field_ids
    )
    return extraer_con_motor(
        entrada, variables, MotorReglasPiloto() if motor is None else motor,
        origen_pdf=origen_pdf, diagnosticar=diagnosticar,
    )


def definiciones_lote(configuracion: dict, field_ids: frozenset[str] | None) -> tuple[Definicion, ...]:
    try:
        return componer_definiciones(configuracion, field_ids)
    except DefinicionesIncompatibles:
        raise ErrorLoteClinico(("variable_id",), "una variable tiene definiciones de extracción incompatibles") from None
