from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, TypeAdapter

from .integridad_documental import ErrorIntegridad
from .documental import (EntradaColeccion, ReferenciaColeccion, CitaPropuestaTexto, EntradaDocumental, EntradaTexto, EntregaDocumental, Incidencia, IncidenciaTexto,
                         IntervaloTexto, Modelo, ReferenciaBloqueTexto, ReferenciaDocumental)
from .integridad_clinica import (
    DesenlaceBusqueda,
    EstadoClinico,
    EstadoEvaluacion,
    ParteSustentada,
    Polaridad,
    PrecisionFecha,
    RolMencion,
    Sujeto,
    TipoRelacion,
    comprobar_integridad,
)


class FechaDocumentada(Modelo):
    expresion: str
    precision: PrecisionFecha


class Evidencia(Modelo):
    referencia: ReferenciaDocumental
    fragmento: str
    aporta: list[ParteSustentada]
    fecha_documento: FechaDocumentada | None = None


class Mencion(Modelo):
    id: str
    rol: RolMencion
    polaridad: Polaridad
    sujeto: Sujeto
    evidencias: list[Evidencia]
    valor: str | int | FiniteFloat | None = None
    unidad: str | None = None
    temporalidad: str | None = None
    fecha_hecho: FechaDocumentada | None = None


class PistaRevision(Modelo):
    """Valor sugerido y ubicaciones para revisar, sin afirmaciones de respaldo."""

    id: str
    valor: str | int | FiniteFloat
    unidad: str | None = None
    polaridad: Polaridad
    sujeto: Sujeto
    fecha_hecho: FechaDocumentada | None = None
    bloques: list[ReferenciaDocumental] = Field(default_factory=list)


class Relacion(Modelo):
    primera_id: str
    segunda_id: str
    tipo: TipoRelacion


class Cobertura(Modelo):
    documentos_evaluados: list[str]
    incidencias: list[Incidencia] = Field(default_factory=list)
    desenlace_busqueda: DesenlaceBusqueda | None = None


class ResultadoClinico(Modelo):
    id: str
    variable_id: str
    cobertura: Cobertura
    definicion_ref: str | None = None
    evaluacion: EstadoEvaluacion = "evaluada"
    estado: EstadoClinico | None = None
    ambito_temporal: str | None = None
    seleccion_temporal_pendiente: bool = False
    motivo: str | None = None
    menciones: list[Mencion] = Field(default_factory=list)
    relaciones: list[Relacion] = Field(default_factory=list)
    pistas_revision: list[PistaRevision] = Field(default_factory=list, exclude_if=lambda pistas: not pistas)


class SalidaClinica(Modelo):
    entrada_documental_id: str
    resultados: list[ResultadoClinico]


def _comprobar_pistas(salida: SalidaClinica, documental: EntradaDocumental) -> None:
    bloques_admitidos = {
        (doc.id, pagina.numero, bloque.id)
        for doc in documental.documentos if doc.estado_validacion == "admitido"
        for pagina in doc.paginas
        for bloque in pagina.elementos if bloque.clase == "texto" and bloque.contenido.strip()
    }
    for i, resultado in enumerate(salida.resultados):
        ids = {m.id for m in resultado.menciones}
        for j, pista in enumerate(resultado.pistas_revision):
            ruta = ("resultados", i, "pistas_revision", j)
            if pista.id in ids:
                raise ErrorIntegridad(ruta + ("id",), "identidad de pista duplicada")
            ids.add(pista.id)
            for ref in pista.bloques:
                if ref.region is not None or (ref.documento_id, ref.pagina, ref.elemento_id) not in bloques_admitidos:
                    raise ErrorIntegridad(ruta + ("bloques",), "bloque de revisión no disponible")


class EvidenciaTexto(Evidencia):
    referencia: IntervaloTexto


class EvidenciaPropuestaTexto(Evidencia):
    referencia: CitaPropuestaTexto


class MencionTexto(Mencion):
    evidencias: list[EvidenciaTexto]


class MencionPropuestaTexto(Mencion):
    evidencias: list[EvidenciaPropuestaTexto]


class CoberturaTexto(Modelo):
    bloques_evaluados: list[ReferenciaBloqueTexto]
    bloques_parciales: list[ReferenciaBloqueTexto]
    incidencias: list[IncidenciaTexto] = Field(default_factory=list)
    desenlace_busqueda: DesenlaceBusqueda | None = None


class ResultadoClinicoTexto(ResultadoClinico):
    cobertura: CoberturaTexto
    menciones: list[MencionTexto] = Field(default_factory=list)


class SalidaClinicaTexto(SalidaClinica):
    esquema: Literal["CLI-001"]
    version_esquema: Literal["1.2"]
    modalidad: Literal["texto_pegado"]
    resultados: list[ResultadoClinicoTexto]


class PistaTexto(PistaRevision):
    bloques: Annotated[list[ReferenciaBloqueTexto], Field(min_length=1, max_length=1)]


class CoberturaTextoAsistida(CoberturaTexto):
    bloques_evaluados: Annotated[list[ReferenciaBloqueTexto], Field(max_length=0)]
    bloques_parciales: Annotated[list[ReferenciaBloqueTexto], Field(max_length=0)]


class ResultadoClinicoTextoAsistido(ResultadoClinicoTexto):
    cobertura: CoberturaTextoAsistida
    estado: Literal["ambiguo_o_insuficiente"]
    menciones: Annotated[list[MencionTexto], Field(max_length=0)] = Field(default_factory=list)
    relaciones: Annotated[list[Relacion], Field(max_length=0)] = Field(default_factory=list)
    pistas_revision: list[PistaTexto] = Field(default_factory=list, exclude_if=lambda pistas: not pistas)


class SalidaClinicaTextoAsistida(SalidaClinicaTexto):
    version_esquema: Literal["1.4"]
    resultados: list[ResultadoClinicoTextoAsistido]


class PistaColeccion(PistaRevision):
    bloques: Annotated[list[ReferenciaColeccion], Field(min_length=1, max_length=2)]


class CoberturaColeccion(Cobertura):
    documentos_evaluados: Annotated[list[str], Field(max_length=0)] = Field(default_factory=list)
    bloques_enviados: list[ReferenciaColeccion]
    acreditada: Literal[False] = False


class ResultadoColeccion(ResultadoClinico):
    cobertura: CoberturaColeccion
    pistas_revision: list[PistaColeccion] = Field(default_factory=list, exclude_if=lambda pistas: not pistas)
    menciones: Annotated[list[Mencion], Field(max_length=0)] = Field(default_factory=list)
    relaciones: Annotated[list[Relacion], Field(max_length=0)] = Field(default_factory=list)
    estado: Literal["ambiguo_o_insuficiente"]
    seleccion_temporal_pendiente: Literal[False] = False


class SalidaColeccion(SalidaClinica):
    esquema: Literal["CLI-001"]
    version_esquema: Literal["1.3"]
    modalidad: Literal["coleccion"]
    resultados: list[ResultadoColeccion]


_PDF = TypeAdapter(SalidaClinica)
_COLECCION = TypeAdapter(SalidaColeccion)
_TEXTO = TypeAdapter(Annotated[SalidaClinicaTexto | SalidaClinicaTextoAsistida,
                               Field(discriminator="version_esquema")])


def _lector(documental):
    if isinstance(documental, EntradaColeccion):
        return _COLECCION
    return _TEXTO if isinstance(documental, EntradaTexto) else _PDF


def referencias_evaluadas(cobertura: Cobertura | CoberturaTexto) -> list[str]:
    if isinstance(cobertura, CoberturaTexto):
        return [ref.bloque_id for ref in cobertura.bloques_evaluados + cobertura.bloques_parciales]
    return cobertura.documentos_evaluados


def _validar(salida: SalidaClinica, documental: EntregaDocumental) -> SalidaClinica:
    comprobar_integridad(salida, documental)
    if isinstance(documental, EntradaDocumental):
        _comprobar_pistas(salida, documental)
    return salida


def desde_datos(datos: object, documental: EntregaDocumental) -> SalidaClinica:
    return _validar(_lector(documental).validate_python(datos), documental)


def desde_json(datos: str, documental: EntregaDocumental) -> SalidaClinica:
    return _validar(_lector(documental).validate_json(datos), documental)


def a_json(salida: SalidaClinica) -> str:
    return salida.model_dump_json()
