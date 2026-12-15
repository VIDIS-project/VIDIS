import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .integridad_documental import (
    ClaseElemento,
    EstadoDocumento,
    EstadoEntrada,
    EstadoPagina,
    NaturalezaPagina,
    comprobar_integridad,
)


# DOC-001 §4 numera las páginas físicas a partir de 1.
type NumeroPagina = Annotated[int, Field(ge=1)]


class Modelo(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class ReferenciaDocumental(Modelo):
    documento_id: str
    pagina: NumeroPagina | None = None
    elemento_id: str | None = None
    region: str | None = None


class Incidencia(Modelo):
    motivo: str
    efecto: str
    referencia: ReferenciaDocumental | None = None


class ElementoRecuperado(Modelo):
    id: str
    clase: ClaseElemento
    contenido: str
    orden: int | None = None
    localizador: str | None = None


class Pagina(Modelo):
    numero: NumeroPagina
    naturaleza: NaturalezaPagina
    estado: EstadoPagina
    elementos: list[ElementoRecuperado]


class Documento(Modelo):
    id: str
    nombre_archivo: str
    estado_validacion: EstadoDocumento
    paginas: list[Pagina]
    numero_paginas: int | None = None


class EntradaDocumental(Modelo):
    id: str
    estado_global: EstadoEntrada
    documentos: list[Documento]
    incidencias: list[Incidencia]


class ReferenciaBloqueTexto(Modelo):
    bloque_id: str


class CitaPropuestaTexto(ReferenciaBloqueTexto):
    inicio: int | None = None
    fin: int | None = None

    @model_validator(mode="after")
    def comprobar_extremos(self):
        presentes = self.model_fields_set & {"inicio", "fin"}
        if presentes and (self.inicio is None or self.fin is None):
            raise ValueError("Indique los dos extremos enteros de la cita")
        return self


class IntervaloTexto(ReferenciaBloqueTexto):
    inicio: Annotated[int, Field(ge=0)]
    fin: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def comprobar_orden(self):
        if self.inicio >= self.fin:
            raise ValueError("Intervalo vacío o invertido")
        return self


class BloqueTexto(Modelo):
    id: Literal["T1"]
    orden: Literal[1]
    contenido: str

    @model_validator(mode="after")
    def comprobar_contenido(self):
        if not self.contenido.strip():
            raise ValueError("El bloque de texto está vacío")
        self.contenido.encode("utf-8")
        return self


class IncidenciaTexto(Incidencia):
    referencia: IntervaloTexto | ReferenciaBloqueTexto | None = None


class EntradaTexto(Modelo):
    esquema: Literal["DOC-001"]
    version_esquema: Literal["1.1"]
    modalidad: Literal["texto_pegado"]
    id: str
    estado_global: Literal["procesado_sin_incidencias_detectadas", "procesado_con_incidencias", "entrada_no_admitida"]
    bloques: Annotated[list[BloqueTexto], Field(max_length=1)]
    incidencias: list[IncidenciaTexto]

    @model_validator(mode="after")
    def comprobar_bloques(self):
        if bool(self.bloques) != (self.estado_global != "entrada_no_admitida"):
            raise ValueError("El bloque no corresponde al estado documental")
        bloques = {bloque.id: bloque.contenido for bloque in self.bloques}
        for incidencia in self.incidencias:
            ref = incidencia.referencia
            if ref is not None and (ref.bloque_id not in bloques or (
                isinstance(ref, IntervaloTexto) and ref.fin > len(bloques[ref.bloque_id])
            )):
                raise ValueError("La incidencia no corresponde a la entrada")
        return self


class NotaColeccion(BloqueTexto):
    id: Annotated[str, Field(pattern=r"^T[1-4]$")]
    orden: Annotated[int, Field(ge=1)]


class FuenteColeccionPDF(Modelo):
    tipo: Literal["pdf"]
    orden: Annotated[int, Field(ge=1)]
    documento: Documento


class FuenteColeccionTexto(Modelo):
    tipo: Literal["texto"]
    orden: Annotated[int, Field(ge=1)]
    bloque: NotaColeccion


type FuenteColeccion = Annotated[FuenteColeccionPDF | FuenteColeccionTexto, Field(discriminator="tipo")]


class BloqueColeccionPDF(Modelo):
    tipo: Literal["pdf"]
    referencia: ReferenciaDocumental


class BloqueColeccionTexto(Modelo):
    tipo: Literal["texto"]
    referencia: ReferenciaBloqueTexto


type ReferenciaColeccion = Annotated[BloqueColeccionPDF | BloqueColeccionTexto, Field(discriminator="tipo")]


class EntradaColeccion(Modelo):
    esquema: Literal["DOC-001"] = "DOC-001"
    version_esquema: Literal["1.2"] = "1.2"
    modalidad: Literal["coleccion"] = "coleccion"
    id: str
    estado_global: Literal["procesado_sin_incidencias_detectadas", "procesado_con_incidencias"]
    fuentes: Annotated[list[FuenteColeccion], Field(min_length=2, max_length=12)]
    incidencias: list[Incidencia]

    @property
    def documentos(self):
        return [fuente.documento for fuente in self.fuentes if fuente.tipo == "pdf"]

    @property
    def bloques(self):
        return [fuente.bloque for fuente in self.fuentes if fuente.tipo == "texto"]

    @model_validator(mode="after")
    def comprobar_fuentes(self):
        if [fuente.orden for fuente in self.fuentes] != list(range(1, len(self.fuentes) + 1)):
            raise ValueError("Orden de fuentes inválido")
        notas = self.bloques
        documentos = self.documentos
        if not 1 <= len(notas) <= 4 or len(documentos) > 8:
            raise ValueError("Cantidad de fuentes inválida")
        if [nota.id for nota in notas] != [f"T{i}" for i in range(1, len(notas) + 1)]:
            raise ValueError("Identidad textual inválida")
        if any(fuente.orden != fuente.bloque.orden for fuente in self.fuentes if fuente.tipo == "texto"):
            raise ValueError("Orden textual inválido")
        if [doc.id for doc in documentos] != [f"D{i}" for i in range(1, len(documentos) + 1)]:
            raise ValueError("Identidad PDF inválida")
        if bool(self.incidencias) != (self.estado_global == "procesado_con_incidencias"):
            raise ValueError("Estado de colección inválido")
        if documentos:
            util = any(e.clase == "texto" and e.contenido.strip() for d in documentos
                       if d.estado_validacion == "admitido" for p in d.paginas for e in p.elementos)
            estado = self.estado_global if util else "sin_contenido_utilizable"
            comprobar_integridad(EntradaDocumental(id=self.id, estado_global=estado,
                                                   documentos=documentos, incidencias=self.incidencias))
        elif self.incidencias:
            raise ValueError("Incidencias PDF sin documentos")
        return self


type EntregaDocumental = EntradaDocumental | EntradaTexto | EntradaColeccion


def desde_datos(datos: object) -> EntregaDocumental:
    if isinstance(datos, dict) and any(k in datos for k in ("esquema", "version_esquema", "modalidad")):
        return (EntradaColeccion if datos.get("modalidad") == "coleccion" else EntradaTexto).model_validate(datos)
    entrada = EntradaDocumental.model_validate(datos)
    comprobar_integridad(entrada)
    return entrada


def desde_json(datos: str) -> EntregaDocumental:
    try:
        forma = json.loads(datos)
    except ValueError:
        # Conserva el error estructural histórico del lector PDF.
        forma = None
    if isinstance(forma, dict) and any(k in forma for k in ("esquema", "version_esquema", "modalidad")):
        return (EntradaColeccion if forma.get("modalidad") == "coleccion" else EntradaTexto).model_validate_json(datos)
    entrada = EntradaDocumental.model_validate_json(datos)
    comprobar_integridad(entrada)
    return entrada


def a_json(entrada: EntregaDocumental) -> str:
    return entrada.model_dump_json()
