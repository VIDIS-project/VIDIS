export type Code = string // Entero decimal canónico, p. ej. "0", "-2", "12".
export type Decimal = string // Decimal finito sin exponente, p. ej. "0", "-2", "12.375".
export type Version = number // Entero seguro JSON, >= 0.
export type OptionState = "si" | "no" | "sin_determinar"
export type OptionStates = Record<Code, OptionState>
export type Scalar =
  | { kind: "code"; value: Code }
  | { kind: "number"; value: Decimal }
  | { kind: "date_dmy"; value: string }
  | { kind: "text"; value: string }
export type Value = Scalar | { kind: "checkbox"; options: OptionStates }
export type Origin = { resultId: string; mentionId: string | null }
export type PdfEvidence = {
  documento_id: string; archivo: string; pagina: number; bloque_id: string; fragmento: string
  readingSource?: "ocr" | null
  ocrBox?: readonly [number, number, number, number] | null
  digitalBox?: readonly [number, number, number, number] | null
  blockBox?: readonly [number, number, number, number] | null
}
export type TextEvidence = { bloque_id: string; inicio: number; fin: number; fragmento: string }
export type SourceEvidence = PdfEvidence | TextEvidence
export type ClinicalState = "respaldado" | "negacion_documentada" | "no_encontrado"
  | "ambiguo_o_insuficiente" | "contradictorio"
export type PreparationState = "validado" | "sin_dato" | "incompatible" | "pendiente"
  | "no_es_campo_de_entrada"
export type IncorporationState = "pendiente" | "excluida" | "proponible"

export type FieldKind = "yesno" | "radio" | "dropdown" | "checkbox" | "number" | "date_dmy"
  | "text" | "calc" | "descriptive"
export type Editor = {
  kind: FieldKind; options: Record<Code, string> | null; absenceCodes: Code[]
  unit: string | null; minimum: Decimal | null; maximum: Decimal | null
  precision: number | null; maxLength: number | null
}
export type DocumentedDate = {
  expression: string; precision: "dia" | "mes" | "anio" | "periodo" | "relativa" | "indeterminada"
}
export type ClinicalEvidence = SourceEvidence & {
  supports: ("mencion" | "fecha_hecho" | "contexto")[]; documentDate: DocumentedDate | null
}
export type ClinicalResult = {
  resultId: string; variableId: string; definitionRef: string | null
  evaluation: "evaluada" | "definicion_insuficiente"; state: ClinicalState | null
  temporalScope: string | null; temporalSelectionPending: boolean; reason: string | null
  coverage: ({ documentIds: string[]; accredited?: false; sent?: string[] } | { evaluatedBlockIds: string[]; partialBlockIds: string[] }) & {
    outcome: "terminada" | "interrumpida" | "truncada" | "fallida" | null
    issues: { reason: string; effect: string; documentId?: string | null
      page?: number | null; blockId: string | null }[]
  }
  mentions: {
    mentionId: string; role: "candidato" | "contextual"
    polarity: "afirmada" | "negada" | "sospechada" | "indeterminada"
    subject: "paciente" | "familiar" | "otra_persona" | "no_determinado"
    value: { kind: "number"; value: Decimal } | { kind: "text"; value: string } | null
    unit: string | null; temporality: string | null; factDate: DocumentedDate | null
    evidence: ClinicalEvidence[]
  }[]
  relations: { firstMentionId: string; secondMentionId: string
    kind: "contradiccion" | "mismo_hecho" | "hechos_distintos" | "incierta" }[]
}
export type ContextReference = ({ kind: "pdf" } & PdfEvidence) | { kind: "texto"; bloque_id: string }
export type EvidenceLink = SourceEvidence | ContextReference

export type Suggestion = {
  resultId: string
  mentionId: string
  value: string | number
  displayValue: string
  optionState: "marcada" | null
  evidence: ClinicalEvidence[]
  reviewRequired?: boolean
  sourceBlocks?: EvidenceLink[]
}
export type ResultField = {
  id: string; row: number | null; label: string
  value: string | number | (string | number)[] | null; displayValue: string | null
  clinicalState: ClinicalState | null; preparationState: PreparationState
  incorporationState: IncorporationState; reviewState: "pendiente"
  evidence: SourceEvidence[]; reason: string | null; visibility: string | null
  editor: Editor | null
  options: { code: Code; label: string; state: "marcada" | "no_marcada" | "indeterminada" }[] | null
  clinicalResults: ClinicalResult[]
  suggestions?: Suggestion[]
}
export type Result = {
  documents: { id: string; filename: string; pdfUrl: string }[]
  fields: ResultField[]
  issues: ({ code: string; message: string } |
    { code: string; message: string; documentId: string; filename: string; page: number | null; effect?: string })[]
}

export type TextResult = Omit<Result, "documents"> & {
  schemaVersion: "1.1" | "1.3"; modality: "texto_pegado"
  textBlocks: { blockId: string; order: number; textUrl: string }[]
}

export type CollectionResult = Omit<Result, "documents"> & {
  schemaVersion: "1.2"; modality: "coleccion"
  sources: { id: string; kind: "pdf" | "texto"; order: number; label: string; url: string | null }[]
}

export type ReviewCommand = { fieldId: string; expectedVersion: Version } & (
  | { kind: "accept" | "reject" | "leave_empty" | "undo" }
  | { kind: "confirm_suggestion"; suggestionOrigin: { resultId: string; mentionId: string } }
  | { kind: "confirm_suggestion"; suggestionOrigins: { resultId: string; mentionId: string }[] }
  | { kind: "correct"; value: Value; suggestionOrigins?: Origin[] }
)
export type ReviewState = "pending" | "accepted" | "corrected" | "rejected" | "empty"
export type Decision = {
  fieldId: string; kind: "accept" | "correct" | "reject" | "leave_empty" | "confirm_suggestion"
  suggestionOrigins?: Origin[]
  originalValue: Value | null; value: Value | null; displayValue: string | null
  originalOrigins: Origin[]; source: "humana"; actor: string; decidedAt: string; version: Version
}
export type Condition = {
  ruleRef: string; expression: string; state: "cumplida" | "incumplida" | "no_evaluable"
  reason: string
  operands: { fieldId: string; optionCode: Code | null; value: string | OptionState | null
    source: "automatica" | "humana" | "desconocida" }[]
}
export type ReviewField = {
  fieldId: string; state: ReviewState; validation: "validado" | "sin_valor" | "incompatible"
  visibility: { state: "aplica" | "no_aplica" | "pendiente_de_determinar" | "sin_condicion"
    description: string | null; condition: Condition | null }
  incorporation: { state: IncorporationState; ruleRef: string | null
    additionalRule: "ausente" | "no_aplica" | "condicional"; allowPartial: boolean
    reason: string; condition: Condition | null }
  invalidation: { atVersion: Version; causedByFieldId: string; previousDecision: Decision } | null
}
export type ReviewSnapshot = {
  schemaVersion: "1.0" | "1.1" | "1.2" | "1.3"; executionId: string; version: Version
  decisions: Decision[]; fields: ReviewField[]; reviewedSet: ReviewedSet
}
export type ReviewOperation = { changed: boolean; invalidatedFieldIds: string[]; review: ReviewSnapshot }

export type ReviewedValue =
  | { kind: "scalar"; value: Scalar; origins: Origin[] }
  | { kind: "checkbox"; options: { optionCode: Code; value: 0 | 1; origins: Origin[] }[] }
export type ReviewedSet = {
  schemaVersion: "1.0" | "1.1" | "1.2" | "1.3"; executionId: string; reviewVersion: Version
  base: { documentDeliveryId: string; configurationRef: string; dictionaryRef: string
    preparationVersion: "1" | "2.0" | "1.1" | "2.1" | "1.2" | "2.2" | "1.3" | "2.3" }
  assignments: ({ fieldId: string; decisionVersion: Version; ruleRef: string
    source: "automatica_aceptada" | "humana" } & ReviewedValue)[]
}
