"""Servicio de aplicación compartido por el comando local y la web."""

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from json import dumps
from logging import getLogger
from pathlib import Path
from typing import Literal
from uuid import uuid4

from .cli import ErrorLoteClinico, extraer
from .config import ConfigError, load_config
from .contracts import clinico
from .contracts import documental as contrato_documental
from .contracts import preparacion as contrato_preparacion
from .contracts.integridad_clinica import ErrorIntegridad
from .diagnosticos import Codigo
from .doc import FuentePDF, LimitesLectura, leer_pdf_digital, leer_texto_pegado
from .motor_extraccion import MotorExtraccion, PresupuestoColeccion
from .procedencia_llm import ErrorProcedenciaSintetica
from .rcp import preparar, verificar_preparacion

Etapa = Literal["documental", "clinica", "preparacion"]


@dataclass(frozen=True)
class DesenlaceEtapa:
    estado: Literal["ejecutada", "bloqueada", "fallida"]
    codigo: str | None = None
    motivo: str | None = None
    referencias: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class IncidenciaClinica:
    codigo: Codigo
    ordinal: int | None


@dataclass(frozen=True)
class RecorridoDigital:
    resumen: dict[Etapa, DesenlaceEtapa]
    documental: contrato_documental.EntregaDocumental | None = None
    clinica: clinico.SalidaClinica | None = None
    preparacion: contrato_preparacion.EntregaPreparacion | None = None
    campos: list[dict] | None = None
    configuracion: dict | None = None
    configuracion_completa: dict | None = None
    seleccion: tuple[str, ...] = ()
    diagnosticos: tuple[IncidenciaClinica, ...] = ()
    diagnostico_id: str | None = None

    def primer_impedimento(self) -> tuple[Etapa, DesenlaceEtapa] | None:
        return next(((etapa, desenlace) for etapa, desenlace in self.resumen.items()
                     if desenlace.estado != "ejecutada"), None)

    def paquete_local(self) -> dict:
        paquete = {
            "version": 1,
            "version_contrato_clinico": "1.1",
            "resumen": {etapa: asdict(desenlace) for etapa, desenlace in self.resumen.items()},
        }
        if self.diagnosticos:
            paquete["diagnosticos"] = [
                _registro_diagnostico(self.diagnostico_id, d) for d in self.diagnosticos
            ]
        if self.documental is not None:
            paquete["documental"] = self.documental.model_dump(mode="json")
        if self.clinica is not None:
            paquete["clinica"] = self.clinica.model_dump(mode="json")
        if self.preparacion is not None:
            paquete["preparacion"] = self.preparacion.model_dump(mode="json", exclude={"clinica"})
            paquete["campos"] = self.campos
        return paquete


def _registro_diagnostico(ejecucion: str, incidencia: IncidenciaClinica) -> dict:
    return {"ejecucion": ejecucion, "fase": "clinica", "ordinal": incidencia.ordinal,
            "codigo": incidencia.codigo.value}


def _sin_clinica(resumen: dict[Etapa, DesenlaceEtapa],
                 entrada: contrato_documental.EntradaDocumental | None,
                 desenlace: DesenlaceEtapa, configuracion: dict | None = None) -> RecorridoDigital:
    resumen["clinica"] = desenlace
    referencias = ({"campos": [campo["id"] for campo in configuracion["fields"]]}
                   if configuracion is not None else {})
    resumen["preparacion"] = DesenlaceEtapa(
        "bloqueada", "sin_entrega_clinica", "Falta una entrega clínica válida.", referencias,
    )
    return RecorridoDigital(resumen, documental=entrada, configuracion=configuracion)


def ejecutar(pdfs: Sequence[Path | FuentePDF], config: Path | dict, single_patient: bool | None = None,
             informar: Callable[[Etapa], None] | None = None, *,
             motor: MotorExtraccion | None = None, field_ids: frozenset[str] | None = None,
             limites_lectura: LimitesLectura | None = None,
             texto: str | None = None, notas: tuple[tuple[int, str], ...] = (), limite_texto: int = 8000) -> RecorridoDigital:
    resumen: dict[Etapa, DesenlaceEtapa] = {}
    diagnosticos = []
    diagnostico_id = uuid4().hex

    def diagnosticar(ordinal: int | None, codigo: Codigo) -> None:
        incidencia = IncidenciaClinica(codigo, ordinal)
        diagnosticos.append(incidencia)
        registro = _registro_diagnostico(diagnostico_id, incidencia)
        getLogger("cu04.diagnosticos").warning("%s", dumps(registro), extra={"cu04": registro})
    if informar:
        informar("documental")
    try:
        lectura = {} if limites_lectura is None else {"limites": limites_lectura}
        if notas:
            if texto is not None or single_patient is not True:
                raise ValueError("Declaración o modalidad incompatible")
            pdf = leer_pdf_digital(pdfs, single_patient, **lectura) if pdfs else None
            notas_por_orden = dict(notas)
            documentos = iter(pdf.documentos if pdf else ())
            fuentes = []
            for orden in range(1, len(notas) + len(pdfs) + 1):
                if orden in notas_por_orden:
                    bloque = contrato_documental.NotaColeccion(
                        id=f"T{sum(n <= orden for n in notas_por_orden)}",
                        orden=orden, contenido=notas_por_orden[orden],
                    )
                    fuentes.append(contrato_documental.FuenteColeccionTexto(tipo="texto", orden=orden, bloque=bloque))
                else:
                    fuentes.append(contrato_documental.FuenteColeccionPDF(tipo="pdf", orden=orden, documento=next(documentos)))
            incidencias = pdf.incidencias if pdf else []
            entrada = contrato_documental.EntradaColeccion(
                id=uuid4().hex, fuentes=fuentes, incidencias=incidencias,
                estado_global="procesado_con_incidencias" if incidencias else "procesado_sin_incidencias_detectadas",
            )
        elif texto is None:
            entrada = leer_pdf_digital(pdfs, single_patient, **lectura)
        else:
            if pdfs:
                raise ValueError("La entrada textual debe ser exclusiva")
            entrada = leer_texto_pegado(texto, single_patient, max_caracteres=limite_texto)
        entrada = contrato_documental.desde_datos(entrada.model_dump())
    except Exception:
        resumen["documental"] = DesenlaceEtapa(
            "fallida", "fallo_documental", "No se pudo obtener una entrega documental válida.",
        )
        return _sin_clinica(resumen, None, DesenlaceEtapa(
            "bloqueada", "sin_entrega_documental", "Falta una entrega documental válida.",
        ))
    resumen["documental"] = DesenlaceEtapa("ejecutada")

    if entrada.estado_global == "entrada_no_admitida":
        motivo = entrada.incidencias[0].motivo if entrada.incidencias else "La entrada documental no fue admitida."
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "bloqueada", entrada.estado_global, motivo,
        ))
    try:
        configuracion = load_config(config) if isinstance(config, Path) else config
    except ConfigError as error:
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "bloqueada", "configuracion_invalida", str(error),
        ))
    except Exception:
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "fallida", "fallo_configuracion", "No se pudo validar la configuración del recorrido.",
        ))

    lote = "clinical" in configuracion
    conocidos = {campo["id"] for campo in configuracion["fields"]}
    if field_ids is not None and not field_ids <= conocidos or lote and field_ids is None:
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "bloqueada", "seleccion_invalida", "Indica una selección explícita de campos disponibles.",
        ))
    if (notas or lote and field_ids) and motor is None:
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "bloqueada", "motor_no_compatible", "Los lotes experimentales requieren un motor compatible.",
        ))
    campos = [campo for campo in configuracion["fields"] if field_ids is None or campo["id"] in field_ids]
    ids = [campo["id"] for campo in campos]
    variables = list(dict.fromkeys(campo.get("variable_id", campo["id"]) for campo in campos))
    vista_config = {**configuracion, "fields": campos}
    seleccion = {} if field_ids is None else {"field_ids": field_ids}
    if informar:
        informar("clinica")
    try:
        opciones = {}
        if motor is not None:
            fuentes = (pdfs,) if isinstance(pdfs, Path) else pdfs
            rutas = (pdf if isinstance(pdf, Path) else pdf.ruta for pdf in fuentes)
            opciones = {
                "motor": motor, "origen_pdf": tuple(ruta for ruta in rutas if ruta is not None),
                "diagnosticar": diagnosticar,
            }
        extraccion = extraer(entrada, configuracion, **opciones, **seleccion)
        extraccion = clinico.desde_datos(extraccion.model_dump(), entrada)
        if [resultado.variable_id for resultado in extraccion.resultados] != variables:
            raise ErrorLoteClinico(("resultados",), "la entrega no corresponde a la selección")
    except PresupuestoColeccion:
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "bloqueada", "collection_exceeds_inference_budget",
            "El presupuesto no permite combinar las fuentes recuperadas. Reduce la colección.",
        ), vista_config)
    except ErrorProcedenciaSintetica:
        return _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "bloqueada", "inferencia_no_permitida", "La solicitud no está habilitada para inferencia sintética.",
            {"variables": variables},
        ), vista_config)
    except Exception as error:
        if isinstance(error, ErrorLoteClinico):
            diagnosticar(None, Codigo.LOTE)
        elif isinstance(error, ErrorIntegridad):
            diagnosticar(None, Codigo.INTEGRIDAD)
        else:
            diagnosticar(None, Codigo.EJECUCION)
        recorrido = _sin_clinica(resumen, entrada, DesenlaceEtapa(
            "fallida", "fallo_clinico", "No se pudo obtener una entrega clínica válida.",
            {"variables": variables},
        ), vista_config)
        return replace(recorrido, diagnosticos=tuple(diagnosticos), diagnostico_id=diagnostico_id)
    resumen["clinica"] = DesenlaceEtapa("ejecutada")

    if informar:
        informar("preparacion")
    try:
        preparada, campos = preparar(entrada, extraccion, configuracion, **seleccion)
        if preparada.version_esquema != "1":
            preparada = verificar_preparacion(preparada, entrada, extraccion, configuracion, **seleccion)
        else:
            preparada = contrato_preparacion.desde_datos(preparada.model_dump(), extraccion)
        if [campo.campo_id for campo in preparada.campos] != ids or [campo["campo_id"] for campo in campos] != ids:
            raise ValueError("La preparación no corresponde a los campos seleccionados")
    except Exception:
        resumen["preparacion"] = DesenlaceEtapa(
            "fallida", "fallo_preparacion", "No se pudo obtener una entrega de preparación válida.",
            {"campos": ids},
        )
        return RecorridoDigital(resumen, entrada, extraccion, configuracion=vista_config,
                                diagnosticos=tuple(diagnosticos), diagnostico_id=diagnostico_id if diagnosticos else None)
    resumen["preparacion"] = DesenlaceEtapa("ejecutada")
    return RecorridoDigital(resumen, entrada, extraccion, preparada, campos, vista_config,
                            configuracion_completa=configuracion, seleccion=tuple(ids),
                            diagnosticos=tuple(diagnosticos), diagnostico_id=diagnostico_id if diagnosticos else None)
