"""Contratos HTTP v1 y adaptación explícita de la vista del piloto."""

from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from ..config import diccionario_rcp
from ..contracts.clinico import (
    CoberturaColeccion, CoberturaTexto, DesenlaceBusqueda, EstadoClinico, EstadoEvaluacion, FechaDocumentada, ParteSustentada, Polaridad,
    PrecisionFecha, ResultadoClinico, RolMencion, Sujeto, TipoRelacion,
)
from ..contracts.documental import EntradaColeccion, EntradaDocumental, EntradaTexto, IntervaloTexto
from ..contracts.preparacion import TipoCampo
from ..diagnosticos import MENSAJES
from ..motor_extraccion import bloques_evaluables, planificar_coleccion
from ..revision import canonical_decimal, texto_clinico_revisable
from ..orquestacion import Etapa, RecorridoDigital
from ..rcp import evidencia_revision, sugerencias_para_campo

ExampleId = Literal["seguimiento", "consulta"]
State = Literal["recibida", "en_curso", "completada", "completada_con_incidencias", "bloqueada", "fallida"]
COMPLETED = ("completada", "completada_con_incidencias")

def _inventario():
    source = Path(__file__).resolve().parents[3] / "specs" / "variables-prioritarias-redcap.md"
    table = source.read_text(encoding="utf-8").split("## Opciones y códigos", 1)[0]
    pattern = r"^\| \d+(?:[–-]\d+)? \| ([^|]+) \| (\d+) \| `([^`]+)` \| ([^|]+) \|"
    return {code: (int(row), label.strip(), form.strip())
            for form, row, code, label in re.findall(pattern, table, re.MULTILINE)}


INVENTORY = _inventario()


class Issue(BaseModel):
    code: str
    message: str
    stage: Etapa | None = Field(default=None, exclude_if=lambda value: value is None)
    variableOrdinal: int | None = Field(default=None, exclude_if=lambda value: value is None)
    diagnosticId: str | None = Field(default=None, exclude_if=lambda value: value is None)
    diagnosticCode: str | None = Field(default=None, exclude_if=lambda value: value is None)


class DocumentIssue(Issue):
    effect: str
    documentId: str
    filename: str
    page: int | None = None


class ErrorResponse(BaseModel):
    detail: Issue


class ReviewConflictIssue(Issue):
    code: Literal["review_version_conflict"] = "review_version_conflict"
    currentVersion: Annotated[int, Field(ge=0, le=2**53 - 1)]


class ReviewConflictResponse(BaseModel):
    detail: ReviewConflictIssue


class SessionInfo(BaseModel):
    token: str
    expiresIn: int


class Example(BaseModel):
    id: ExampleId
    title: str
    filename: str


class CatalogField(BaseModel):
    id: str
    row: int | None
    label: str
    available: bool
    status: Literal["no_disponible", "experimental", "validado"]


class CatalogGroup(BaseModel):
    name: str
    fields: list[CatalogField]


def catalog_groups(examples: list[str], uploads: list[str], configuration: dict | None) -> list[CatalogGroup]:
    entries = dict(INVENTORY)
    if configuration is not None:
        definitions = {item["id"]: item for item in configuration["clinical"]}
        for field in configuration["fields"]:
            variable = definitions[field["variable_id"]]
            entries.setdefault(field["id"], (None, variable["label"], variable["form"]))
    available = set(examples) | set(uploads)
    groups = defaultdict(list)
    for code, (row, label, form) in entries.items():
        groups[form].append(CatalogField(id=code, row=row, label=label, available=code in available,
                                        status="experimental" if code in available else "no_disponible"))
    return [CatalogGroup(name=name, fields=fields) for name, fields in groups.items()]


class Presentation(BaseModel):
    version: Literal[1] = 1
    examples: list[Example]
    fieldIds: list[str]
    uploadFieldIds: list[str]
    catalog: list[CatalogGroup]
    incorporationEnabled: Literal[False] = False


class TextCapability(BaseModel):
    maxCodePoints: int
    inferenceMaxCodePoints: int


class TextPresentation(Presentation):
    version: Literal[1] = Field(default=1, exclude=True)
    schemaVersion: Literal["1.1"] = "1.1"
    text: TextCapability


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    singlePatient: StrictBool
    fieldIds: Annotated[list[Annotated[str, Field(max_length=64)]], Field(min_length=1, max_length=128)]

    @field_validator("singlePatient")
    @classmethod
    def validate_declaration(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Se requiere la declaración de paciente único")
        return value

    @field_validator("fieldIds")
    @classmethod
    def validate_fields(cls, ids: list[str]) -> list[str]:
        if len(set(ids)) != len(ids):
            raise ValueError("La selección debe contener variables habilitadas distintas")
        return ids


class CollectionSelection(Selection):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    schemaVersion: Literal["1.2"]


class CollectionCapability(BaseModel):
    maxNotes: int
    maxNoteCodePoints: int
    maxTotalCodePoints: int


class CollectionPresentation(TextPresentation):
    schemaVersion: Literal["1.2"] = "1.2"
    collection: CollectionCapability | None = None


class TextSelection(Selection):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    schemaVersion: Literal["1.1"]
    text: str = Field(repr=False)


class StartExecution(Selection):
    exampleId: ExampleId


class ExecutionStatus(BaseModel):
    id: str
    state: State
    stage: Etapa | None = None
    issue: Issue | None = None


class Evidence(BaseModel):
    documento_id: str
    archivo: str
    pagina: int
    bloque_id: str
    fragmento: str
    readingSource: Literal["ocr"] | None = Field(default=None, exclude_if=lambda value: value is None)
    ocrBox: tuple[float, float, float, float] | None = Field(default=None, exclude_if=lambda value: value is None)
    digitalBox: tuple[float, float, float, float] | None = Field(default=None, exclude_if=lambda value: value is None)
    blockBox: tuple[float, float, float, float] | None = Field(default=None, exclude_if=lambda value: value is None)


class Editor(BaseModel):
    kind: TipoCampo
    options: dict[str, str] | None = None
    absenceCodes: list[str]
    unit: str | None = None
    minimum: str | None = None
    maximum: str | None = None
    precision: int | None = None
    maxLength: int | None = None


class Option(BaseModel):
    code: str
    label: str
    state: Literal["marcada", "no_marcada", "indeterminada"]


class DocumentedDate(BaseModel):
    expression: str
    precision: PrecisionFecha


class ClinicalEvidence(Evidence):
    supports: list[ParteSustentada]
    documentDate: DocumentedDate | None


class CoverageIssue(BaseModel):
    reason: str
    effect: str
    documentId: str | None
    page: int | None
    blockId: str | None


class Coverage(BaseModel):
    documentIds: list[str]
    outcome: DesenlaceBusqueda | None
    issues: list[CoverageIssue]


class MentionValue(BaseModel):
    kind: Literal["number", "text"]
    value: str


class ClinicalMention(BaseModel):
    mentionId: str
    role: RolMencion
    polarity: Polaridad
    subject: Sujeto
    value: MentionValue | None
    unit: str | None
    temporality: str | None
    factDate: DocumentedDate | None
    evidence: list[ClinicalEvidence]


class ClinicalRelation(BaseModel):
    firstMentionId: str
    secondMentionId: str
    kind: TipoRelacion


class ClinicalResult(BaseModel):
    resultId: str
    variableId: str
    definitionRef: str | None
    evaluation: EstadoEvaluacion
    state: EstadoClinico | None
    temporalScope: str | None
    temporalSelectionPending: bool
    reason: str | None
    coverage: Coverage
    mentions: list[ClinicalMention]
    relations: list[ClinicalRelation]

class Suggestion(BaseModel):
    resultId: str
    mentionId: str
    value: str | int | float
    displayValue: str
    optionState: Literal["marcada"] | None = None
    evidence: list[ClinicalEvidence]
    reviewRequired: bool = False
    sourceBlocks: list[Evidence] = Field(default_factory=list)

class ResultField(BaseModel):
    id: str
    row: int | None
    label: str
    value: str | int | float | list[str | int] | None
    displayValue: str | None
    clinicalState: EstadoClinico | None
    preparationState: Literal["validado", "sin_dato", "incompatible", "pendiente", "no_es_campo_de_entrada"]
    incorporationState: Literal["pendiente", "excluida", "proponible"]
    reviewState: Literal["pendiente"] = "pendiente"
    evidence: list[Evidence]
    reason: str | None
    editor: Editor | None
    options: list[Option] | None = None
    visibility: str | None = None
    clinicalResults: list[ClinicalResult]
    suggestions: list[Suggestion] = Field(default_factory=list)


class Document(BaseModel):
    id: str
    filename: str
    pdfUrl: str


class ExecutionResult(BaseModel):
    documents: list[Document]
    fields: list[ResultField]
    issues: list[Issue | DocumentIssue]


class PdfContext(Evidence):
    kind: Literal["pdf"] = "pdf"


class TextContext(BaseModel):
    kind: Literal["texto"] = "texto"
    bloque_id: str


class CollectionSuggestion(Suggestion):
    sourceBlocks: list[PdfContext | TextContext] = Field(default_factory=list)


class CollectionCoverage(Coverage):
    accredited: Literal[False] = False
    sent: list[str]


class CollectionClinicalResult(ClinicalResult):
    coverage: CollectionCoverage


class CollectionField(ResultField):
    clinicalResults: list[CollectionClinicalResult]
    suggestions: list[CollectionSuggestion] = Field(default_factory=list)


class CollectionSource(BaseModel):
    id: str
    order: int
    kind: Literal["pdf", "texto"]
    label: str
    url: str | None


class CollectionResult(BaseModel):
    schemaVersion: Literal["1.2"] = "1.2"
    modality: Literal["coleccion"] = "coleccion"
    sources: list[CollectionSource]
    fields: list[CollectionField]
    issues: list[Issue | DocumentIssue]


class TextEvidence(IntervaloTexto):
    fragmento: str


class ClinicalTextEvidence(TextEvidence):
    supports: list[ParteSustentada]
    documentDate: DocumentedDate | None


class TextSuggestion(Suggestion):
    evidence: list[ClinicalTextEvidence]
    sourceBlocks: list[TextContext] = Field(default_factory=list)


class TextCoverageIssue(BaseModel):
    reason: str
    effect: str
    blockId: str | None


class TextCoverage(BaseModel):
    evaluatedBlockIds: list[str]
    partialBlockIds: list[str]
    outcome: DesenlaceBusqueda | None
    issues: list[TextCoverageIssue]


class TextClinicalMention(ClinicalMention):
    evidence: list[ClinicalTextEvidence]


class TextClinicalResult(ClinicalResult):
    coverage: TextCoverage
    mentions: list[TextClinicalMention]


class TextResultField(ResultField):
    evidence: list[TextEvidence]
    clinicalResults: list[TextClinicalResult]
    suggestions: list[TextSuggestion] = Field(default_factory=list)


class TextBlock(BaseModel):
    blockId: str
    order: int
    textUrl: str


class OriginalText(BaseModel):
    schemaVersion: Literal["1.1"] = "1.1"
    blockId: str
    order: int
    text: str = Field(repr=False)


class OriginalCollectionText(OriginalText):
    schemaVersion: Literal["1.2"] = "1.2"
    blockId: str
    order: int


class TextExecutionResult(BaseModel):
    schemaVersion: Literal["1.1", "1.3"] = "1.1"
    modality: Literal["texto_pegado"] = "texto_pegado"
    textBlocks: list[TextBlock]
    fields: list[TextResultField]
    issues: list[Issue]


def _date(value: FechaDocumentada | None) -> DocumentedDate | None:
    return DocumentedDate(expression=value.expresion, precision=value.precision) if value else None


def _decimal(value: int | float | None) -> str | None:
    return canonical_decimal(Decimal(str(value))) if value is not None else None


def _browser_number(value: int | float) -> int | float | str:
    if isinstance(value, int):
        return value if abs(value) <= 2**53 - 1 else str(value)
    decimal = Decimal(str(value))
    return value if Decimal.from_float(value) == decimal and abs(decimal) < 2**53 else canonical_decimal(decimal)


def _reading_metadata(entry: EntradaDocumental):
    pages = {(doc.id, page.numero): page for doc in entry.documentos for page in doc.paginas}
    blocks = {(*ref, block.id): block for ref, page in pages.items() for block in page.elementos}

    def resolve(documento_id: str, pagina: int, bloque_id: str, fragmento: str, **_):
        page = pages.get((documento_id, pagina))
        block = blocks.get((documento_id, pagina, bloque_id))
        if page is None or block is None:
            return {}
        if page.naturaleza not in ("digital", "mixto", "escaneado"):
            return {}
        escaneado = page.naturaleza == "escaneado"
        metadata = {"readingSource": "ocr"} if escaneado else {}
        completo = fragmento == block.contenido
        if block.localizador and (completo or not escaneado):
            try:
                x0, y0, x1, y1 = map(float, block.localizador.split(","))
            except ValueError:
                return metadata
            if 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1:
                clave = ("ocrBox" if escaneado else
                         "digitalBox" if completo and page.naturaleza == "digital" else "blockBox")
                metadata[clave] = (x0, y0, x1, y1)
        return metadata

    return resolve


def _clinical_result(result: ResultadoClinico, filenames: dict[str, str], reading) -> ClinicalResult:
    es_texto = isinstance(result.cobertura, CoberturaTexto)
    modelo_mencion = TextClinicalMention if es_texto else ClinicalMention
    modelo_evidencia = ClinicalTextEvidence if es_texto else ClinicalEvidence
    mentions = []
    for mention in result.menciones:
        value = mention.valor
        if isinstance(value, str):
            tagged = MentionValue(kind="text", value=value)
        elif value is not None:
            tagged = MentionValue(kind="number", value=_decimal(value))
        else:
            tagged = None
        quotes = [(evidence, evidencia_revision(evidence, filenames)) for evidence in mention.evidencias]
        mentions.append(modelo_mencion(
            mentionId=mention.id, role=mention.rol, polarity=mention.polaridad, subject=mention.sujeto,
            value=tagged, unit=mention.unidad, temporality=mention.temporalidad, factDate=_date(mention.fecha_hecho),
            evidence=[
                modelo_evidencia(**quote, supports=evidence.aporta, documentDate=_date(evidence.fecha_documento),
                                 **({} if es_texto else reading(**quote)))
                for evidence, quote in quotes
            ],
        ))
    if es_texto:
        coverage = TextCoverage(
            evaluatedBlockIds=[ref.bloque_id for ref in result.cobertura.bloques_evaluados],
            partialBlockIds=[ref.bloque_id for ref in result.cobertura.bloques_parciales],
            outcome=result.cobertura.desenlace_busqueda,
            issues=[TextCoverageIssue(reason=issue.motivo, effect=issue.efecto,
                                      blockId=issue.referencia.bloque_id if issue.referencia else None)
                    for issue in result.cobertura.incidencias],
        )
        modelo_resultado = TextClinicalResult
    else:
        issues = []
        for issue in result.cobertura.incidencias:
            ref = issue.referencia
            issues.append(CoverageIssue(reason=issue.motivo, effect=issue.efecto,
                                        documentId=ref.documento_id if ref else None,
                                        page=ref.pagina if ref else None, blockId=ref.elemento_id if ref else None))
        coverage = Coverage(documentIds=result.cobertura.documentos_evaluados,
                            outcome=result.cobertura.desenlace_busqueda, issues=issues)
        modelo_resultado = ClinicalResult
        if isinstance(result.cobertura, CoberturaColeccion):
            sent = [
                ref.referencia.bloque_id if ref.tipo == "texto" else
                f"{ref.referencia.documento_id}/p{ref.referencia.pagina}/{ref.referencia.elemento_id}"
                for ref in result.cobertura.bloques_enviados
            ]
            coverage = CollectionCoverage(**coverage.model_dump(), sent=sent)
            modelo_resultado = CollectionClinicalResult
    return modelo_resultado(
        resultId=result.id, variableId=result.variable_id, definitionRef=result.definicion_ref,
        evaluation=result.evaluacion, state=result.estado, temporalScope=result.ambito_temporal,
        temporalSelectionPending=result.seleccion_temporal_pendiente, reason=result.motivo,
        coverage=coverage,
        mentions=mentions, relations=[
            ClinicalRelation(firstMentionId=relation.primera_id, secondMentionId=relation.segunda_id, kind=relation.tipo)
            for relation in result.relaciones
        ],
    )

def present_suggestions(
    rule,
    projected: list[dict],
    clinical_result: ClinicalResult,
    source_block, *, collection=False,
) -> list[Suggestion | TextSuggestion | CollectionSuggestion]:
    suggestions = []
    model = CollectionSuggestion if collection else TextSuggestion if isinstance(clinical_result, TextClinicalResult) else Suggestion

    for suggestion in projected:
        origin = suggestion["origen"]
        value = suggestion["valor"]

        requiere_revision = "bloques_revision" in suggestion
        evidencias = [] if requiere_revision else next(
            m.evidence for m in clinical_result.mentions if m.mentionId == origin["mencion_id"]
        )

        if isinstance(value, (int, float)):
            display = rule.options.get(
                str(value), _decimal(value)
            )
            value = _browser_number(value)
        else:
            display = value

        suggestions.append(model(
            resultId=origin["resultado_id"],
            mentionId=origin["mencion_id"],
            value=value,
            displayValue=display,
            optionState=suggestion.get("estado_opcion"),
            evidence=evidencias,
            reviewRequired=requiere_revision,
            sourceBlocks=[source_block(ref) for ref in suggestion.get("bloques_revision", ())],
        ))

    return suggestions


def present_result(run_id: str, package: RecorridoDigital, *, uploaded: bool,
                   presupuesto_coleccion: int | None = None) -> ExecutionResult | TextExecutionResult | CollectionResult:
    definitions = diccionario_rcp(package.configuracion_completa, field_ids=frozenset(package.seleccion))
    rules = {rule.id: rule for rule in definitions.fields}
    bloques = {(doc.id, pagina.numero, bloque.id): bloque.contenido
               for doc in (() if isinstance(package.documental, EntradaTexto) else package.documental.documentos) for pagina in doc.paginas for bloque in pagina.elementos}

    collection = isinstance(package.documental, EntradaColeccion)

    def source_block(ref):
        if es_texto:
            return TextContext(bloque_id=ref.bloque_id)
        if collection:
            if ref.tipo == "texto":
                return TextContext(bloque_id=ref.referencia.bloque_id)
            ref = ref.referencia
        model = PdfContext if collection else Evidence
        fragmento = bloques[(ref.documento_id, ref.pagina, ref.elemento_id)]
        return model(
            documento_id=ref.documento_id, archivo=filenames[ref.documento_id],
            pagina=ref.pagina, bloque_id=ref.elemento_id, fragmento=fragmento,
            **reading(ref.documento_id, ref.pagina, ref.elemento_id, fragmento),
        )

    es_texto = isinstance(package.documental, EntradaTexto)
    origenes_pdf = () if es_texto else package.documental.documentos
    filenames = {doc.id: doc.nombre_archivo for doc in origenes_pdf}
    reading = None if es_texto else _reading_metadata(package.documental)
    modelo_campo = CollectionField if collection else TextResultField if es_texto else ResultField
    clinical = defaultdict(list)
    for result in package.clinica.resultados:
        clinical[result.variable_id].append(result)
    fields = []
    labels = {item["id"]: item["label"] for item in package.configuracion_completa.get("clinical", [])}
    for view in package.campos:
        field_id = view["campo_id"]
        rule = rules[field_id]
        row, label, _ = INVENTORY.get(field_id, (None, labels.get(rule.variable_id, field_id), ""))
        choices = rule.options
        value = view["valor"]
        results = clinical[rule.variable_id]
        review_candidate = texto_clinico_revisable(rule, results)
        if review_candidate is not None:
            value = review_candidate.data
        display = value
        if isinstance(value, (int, float)):
            display = choices.get(str(value), _decimal(value))
            value = _browser_number(value)
        elif isinstance(value, list):
            display = ", ".join(choices[str(code)] for code in value)
            value = [_browser_number(code) if isinstance(code, int) else code for code in value]
        absence = {*rule.absence_codes, *([rule.absence.code] if rule.absence else [])}
        visibility = view.get("visibilidad")
        if package.preparacion.version_esquema in ("2.0", "2.1", "2.3") and rule.visibility is None:
            visibility = None

        clinical_results = [
            _clinical_result(result, filenames, reading)
            for result in results
        ]

        projected = sugerencias_para_campo(rule, results, value, view.get("opciones", {}))
        suggestions = present_suggestions(rule, projected, clinical_results[0], source_block, collection=collection) if projected else []

        fields.append(modelo_campo(
            id=field_id, row=row, label=label, value=value, displayValue=display,
            clinicalState=view["estado_clinico"], preparationState=view["estado_preparacion"],
            incorporationState=view["incorporacion"], reason=view["motivo"],
            evidence=[TextEvidence(**quote) if es_texto else Evidence(**quote, **reading(**quote))
                      for quote in view["evidencias"]],
            editor=Editor(kind=rule.kind, options=choices or None, absenceCodes=[str(code) for code in sorted(absence)],
                          unit=rule.unit, minimum=_decimal(rule.minimum), maximum=_decimal(rule.maximum),
                          precision=rule.precision, maxLength=rule.max_length) if rule.kind else None,
            options=[Option(code=code, label=choices[code], state=state)
                     for code, state in view["opciones"].items()] if "opciones" in view else None,
            visibility=visibility,
            clinicalResults=clinical_results,
            suggestions=suggestions,
        ))
    documents = [
        Document(id=doc.id, filename=doc.nombre_archivo,
                 pdfUrl=f"/api/executions/{run_id}/documents/{doc.id}")
        for doc in origenes_pdf
        if not (uploaded or collection) or doc.estado_validacion == "admitido"
    ]
    issues = [
        Issue(code=incidencia.codigo, message=MENSAJES[incidencia.codigo], stage="clinica",
              variableOrdinal=incidencia.ordinal, diagnosticId=package.diagnostico_id)
        for incidencia in package.diagnosticos
    ]
    if es_texto:
        blocks = [TextBlock(blockId=block.id, order=block.orden,
                            textUrl=f"/api/executions/{run_id}/text-blocks/{block.id}")
                  for block in package.documental.bloques]
        version = "1.3" if package.preparacion.version_esquema in ("1.3", "2.3") else "1.1"
        return TextExecutionResult(schemaVersion=version, textBlocks=blocks, fields=fields, issues=issues)
    if uploaded:
        for incidencia in package.documental.incidencias:
            ref = incidencia.referencia
            if ref is not None and ref.documento_id in filenames:
                issues.append(DocumentIssue(
                    code="limited_reading", message=incidencia.motivo, effect=incidencia.efecto, documentId=ref.documento_id,
                    filename=filenames[ref.documento_id], page=ref.pagina,
                ))
            else:
                issues.append(Issue(code="limited_reading", message=incidencia.motivo))
    elif package.documental.incidencias:
        issues.append(Issue(code="limited_reading", message="La recuperación de texto digital tiene limitaciones."))
    if collection:
        evaluables = list(bloques_evaluables(package.documental))
        if presupuesto_coleccion is not None and evaluables:
            _, omitidos = planificar_coleccion(evaluables, presupuesto_coleccion)
            issues.extend(
                Issue(code="collection_context_omitted", stage="clinica",
                      message=f"{fuente}: fuera del contexto por el límite de inferencia ({cantidad} de {total} bloques).")
                for fuente, (cantidad, total) in omitidos.items()
            )
        urls = {doc.id: doc.pdfUrl for doc in documents}
        sources = [
            CollectionSource(id=f.documento.id, order=f.orden, kind="pdf",
                             label=f.documento.nombre_archivo, url=urls.get(f.documento.id))
            if f.tipo == "pdf" else CollectionSource(
                id=f.bloque.id, order=f.orden, kind="texto", label=f"Texto {f.bloque.id[1:]}",
                url=f"/api/executions/{run_id}/text-blocks/{f.bloque.id}",
            )
            for f in package.documental.fuentes
        ]
        return CollectionResult(sources=sources, fields=fields, issues=issues)
    return ExecutionResult(documents=documents, fields=fields, issues=issues)
