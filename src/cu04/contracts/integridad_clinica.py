from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from .documental import EntradaColeccion, EntradaTexto, IntervaloTexto
from .integridad_documental import ErrorIntegridad

if TYPE_CHECKING:
    from .clinico import SalidaClinica
    from .documental import EntregaDocumental


EstadoClinico = Literal[
    "respaldado", "negacion_documentada", "no_encontrado", "ambiguo_o_insuficiente", "contradictorio"
]
DesenlaceBusqueda = Literal["terminada", "interrumpida", "truncada", "fallida"]
EstadoEvaluacion = Literal["evaluada", "definicion_insuficiente"]
RolMencion = Literal["candidato", "contextual"]
Polaridad = Literal["afirmada", "negada", "sospechada", "indeterminada"]
Sujeto = Literal["paciente", "familiar", "otra_persona", "no_determinado"]
PrecisionFecha = Literal["dia", "mes", "anio", "periodo", "relativa", "indeterminada"]
ParteSustentada = Literal["mencion", "fecha_hecho", "contexto"]
TipoRelacion = Literal["contradiccion", "mismo_hecho", "hechos_distintos", "incierta"]


class ErrorCitaLiteral(ErrorIntegridad):
    """El fragmento no aparece en el bloque referenciado."""


def comprobar_fragmento_literal(fragmento: str, contenido: str, ruta: tuple[str | int, ...]) -> None:
    if not fragmento.strip() or fragmento not in contenido:
        raise ErrorCitaLiteral(ruta, "la cita clínica no coincide con el bloque documental")


def comprobar_integridad(
    salida: SalidaClinica,
    documental: EntregaDocumental,
) -> None:
    from .clinico import CoberturaTexto, SalidaClinicaTexto, SalidaClinicaTextoAsistida, SalidaColeccion, referencias_evaluadas

    if isinstance(documental, EntradaColeccion) != isinstance(salida, SalidaColeccion):
        raise ErrorIntegridad(("modalidad",), "modalidad clínica incompatible con la entrada")
    if isinstance(salida, SalidaColeccion):
        _comprobar_coleccion(salida, documental)
    es_texto = isinstance(documental, EntradaTexto)
    if es_texto != isinstance(salida, SalidaClinicaTexto):
        raise ErrorIntegridad(("modalidad",), "modalidad clínica incompatible con la entrada")
    bloques = {bloque.id: bloque.contenido for bloque in documental.bloques} if es_texto else {}
    if isinstance(salida, SalidaClinicaTextoAsistida):
        for resultado in salida.resultados:
            ids = {m.id for m in resultado.menciones}
            for pista in resultado.pistas_revision:
                if pista.id in ids or any(not bloques.get(ref.bloque_id, "").strip() for ref in pista.bloques):
                    raise ErrorIntegridad(("pistas_revision",), "identidad o bloque de pista no disponible")
                ids.add(pista.id)
    if salida.entrada_documental_id != documental.id:
        raise ErrorIntegridad(("entrada_documental_id",), "entrada documental distinta")

    documentos = {
        documento.id: {
            pagina.numero: {elemento.id: elemento for elemento in pagina.elementos}
            for pagina in documento.paginas
        }
        for documento in (() if es_texto else documental.documentos)
    }

    ids_resultado: set[str] = set()
    for i, resultado in enumerate(salida.resultados):
        ruta = ("resultados", i)
        if resultado.id in ids_resultado:
            raise ErrorIntegridad(ruta + ("id",), "resultado duplicado")
        ids_resultado.add(resultado.id)

        # CLI-001 §§4 y 5.5 separan la evaluación, su motivo y las menciones contextuales.
        evaluada = resultado.evaluacion == "evaluada"
        if evaluada != (resultado.estado is not None):
            raise ErrorIntegridad(ruta + ("estado",), "estado clínico incompatible con la evaluación")
        if evaluada and not resultado.definicion_ref:
            raise ErrorIntegridad(ruta + ("definicion_ref",), "falta la referencia de la definición evaluada")
        if resultado.estado in (None, "no_encontrado", "ambiguo_o_insuficiente"):
            if not resultado.motivo or not resultado.motivo.strip():
                raise ErrorIntegridad(ruta + ("motivo",), "falta el motivo del resultado")
        documentos_evaluados = referencias_evaluadas(resultado.cobertura)
        if isinstance(resultado.cobertura, CoberturaTexto):
            if (len(documentos_evaluados) != len(set(documentos_evaluados))
                    or not set(documentos_evaluados) <= bloques.keys()):
                raise ErrorIntegridad(ruta + ("cobertura",), "cobertura de bloques inválida")
            completos = {ref.bloque_id for ref in resultado.cobertura.bloques_evaluados}
            if resultado.cobertura.desenlace_busqueda == "terminada" and completos != bloques.keys():
                raise ErrorIntegridad(ruta + ("cobertura",), "faltan bloques evaluados por completo")
        if resultado.estado == "no_encontrado":
            if documental.estado_global == "sin_contenido_utilizable":
                raise ErrorIntegridad(ruta + ("estado",), "no encontrado incompatible con DOC-001 sin contenido utilizable")
            if not documentos_evaluados:
                raise ErrorIntegridad(ruta + ("cobertura",), "falta cobertura evaluada para no encontrado")
            if resultado.cobertura.desenlace_busqueda != "terminada":
                raise ErrorIntegridad(
                    ruta + ("cobertura", "desenlace_busqueda"),
                    "no encontrado requiere una búsqueda terminada",
                )

        candidatos = [mencion for mencion in resultado.menciones if mencion.rol == "candidato"]
        if resultado.estado == "respaldado" and not candidatos:
            raise ErrorIntegridad(ruta + ("menciones",), "falta el candidato respaldado")
        if resultado.estado == "negacion_documentada" and not any(
            candidato.polaridad == "negada" for candidato in candidatos
        ):
            raise ErrorIntegridad(ruta + ("menciones",), "falta el candidato negado")
        if resultado.estado == "contradictorio" and len(candidatos) < 2:
            raise ErrorIntegridad(ruta + ("menciones",), "faltan candidatos discrepantes")

        for j, documento_id in enumerate(documentos_evaluados):
            if documento_id not in (bloques if es_texto else documentos):
                raise ErrorIntegridad(
                    ruta + ("cobertura", "documentos_evaluados", j), "documento inexistente"
                )

        for j, incidencia in enumerate(resultado.cobertura.incidencias):
            # La cobertura conserva las advertencias de DOC-001 tal como se recibieron.
            if incidencia not in documental.incidencias:
                raise ErrorIntegridad(ruta + ("cobertura", "incidencias", j), "incidencia ajena a DOC-001")

        ids_mencion: set[str] = set()
        for j, mencion in enumerate(resultado.menciones):
            ruta_mencion = ruta + ("menciones", j)
            if mencion.id in ids_mencion:
                raise ErrorIntegridad(ruta_mencion + ("id",), "mención duplicada")
            ids_mencion.add(mencion.id)

            if resultado.estado in (None, "no_encontrado") and mencion.rol == "candidato":
                raise ErrorIntegridad(ruta_mencion + ("rol",), "candidato incompatible con el resultado")

            # CLI-001 §§5.1 y 5.5 exigen procedencia para la mención y para la fecha si se afirma.
            partes = {parte for evidencia in mencion.evidencias for parte in evidencia.aporta}
            if "mencion" not in partes:
                raise ErrorIntegridad(ruta_mencion + ("evidencias",), "falta evidencia de la mención")
            if mencion.fecha_hecho is not None and "fecha_hecho" not in partes:
                raise ErrorIntegridad(ruta_mencion + ("fecha_hecho",), "falta evidencia de la fecha del hecho")

            for k, evidencia in enumerate(mencion.evidencias):
                ref = evidencia.referencia
                ruta_ref = ruta_mencion + ("evidencias", k, "referencia")
                if isinstance(ref, IntervaloTexto):
                    if ref.bloque_id not in documentos_evaluados or ref.bloque_id not in bloques:
                        raise ErrorIntegridad(ruta_ref, "bloque de texto fuera de cobertura")
                    original = bloques[ref.bloque_id]
                    if (not 0 <= ref.inicio < ref.fin <= len(original) or not evidencia.fragmento.strip()
                            or original[ref.inicio:ref.fin] != evidencia.fragmento):
                        raise ErrorCitaLiteral(ruta_ref, "la cita no coincide con su intervalo")
                    continue
                paginas = documentos.get(ref.documento_id)
                if paginas is None:
                    raise ErrorIntegridad(ruta_ref + ("documento_id",), "documento inexistente")
                if ref.documento_id not in documentos_evaluados:
                    raise ErrorIntegridad(ruta_ref + ("documento_id",), "evidencia fuera de la cobertura evaluada")
                if ref.pagina is None or ref.pagina not in paginas:
                    raise ErrorIntegridad(ruta_ref + ("pagina",), "página sin referencia válida")
                if ref.elemento_id is None or ref.elemento_id not in paginas[ref.pagina]:
                    raise ErrorIntegridad(ruta_ref + ("elemento_id",), "elemento sin referencia válida")
                elemento = paginas[ref.pagina][ref.elemento_id]
                comprobar_fragmento_literal(
                    evidencia.fragmento, elemento.contenido,
                    ruta_mencion + ("evidencias", k, "fragmento"),
                )

        for j, relacion in enumerate(resultado.relaciones):
            ruta_relacion = ruta + ("relaciones", j)
            if relacion.primera_id not in ids_mencion:
                raise ErrorIntegridad(ruta_relacion + ("primera_id",), "mención inexistente")
            if relacion.segunda_id not in ids_mencion:
                raise ErrorIntegridad(ruta_relacion + ("segunda_id",), "mención inexistente")
            if relacion.primera_id == relacion.segunda_id:
                raise ErrorIntegridad(ruta_relacion, "la relación requiere dos menciones distintas")


def _comprobar_coleccion(salida, documental):
    from ..motor_extraccion import bloques_evaluables

    disponibles = {(doc, pagina, bloque.id) for doc, pagina, bloque in bloques_evaluables(documental)}

    def clave(item):
        ref = item.referencia
        if item.tipo == "texto":
            return None, None, ref.bloque_id
        if ref.region is not None:
            raise ErrorIntegridad(("referencia",), "región incompatible con el inventario")
        return ref.documento_id, ref.pagina, ref.elemento_id

    for resultado in salida.resultados:
        enviados = [clave(ref) for ref in resultado.cobertura.bloques_enviados]
        if len(set(enviados)) != len(enviados) or not set(enviados) <= disponibles:
            raise ErrorIntegridad(("cobertura",), "bloque enviado fuera de inventario")
        ids = set()
        for pista in resultado.pistas_revision:
            refs = [clave(ref) for ref in pista.bloques]
            if pista.id in ids or len(set(refs)) != len(refs) or not set(refs) <= set(enviados):
                raise ErrorIntegridad(("pistas_revision",), "identidad o bloque de pista no disponible")
            ids.add(pista.id)
