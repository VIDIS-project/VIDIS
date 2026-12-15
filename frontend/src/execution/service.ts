import type { PresentationCatalog } from "../variables/catalog"
import type { ClinicalResult, Editor, ResultField as HttpResultField, SourceEvidence, Suggestion } from "../review/contract"
import type { CsvExport, ResearchCsvExport } from "./csv-export"
import type { RedcapUpdate } from "./redcap-update"
import type { RemoteReview } from "../review/remote-review"
import type { SettingsService } from "../settings/service"
import type { FieldReview, ReviewCommand, ReviewResponse, ReviewState } from "../review/types"

export interface Example {
  id: string
  title: string
  filename: string
  pdfUrl?: string
}

export type Evidence = SourceEvidence

export interface ResultField extends Pick<HttpResultField,
  "id" | "row" | "label" | "displayValue" | "clinicalState" | "preparationState" |
  "incorporationState" | "reviewState" | "reason"> {
  value: string | number | readonly (string | number)[] | null
  evidence: readonly Evidence[]
  editor?: (Pick<Editor, "kind"> & Partial<Omit<Editor, "kind" | "options">> & {
    options?: Readonly<Record<string, string | undefined>> | null
  }) | null
  options?: Readonly<NonNullable<HttpResultField["options"]>> | null
  visibility?: string | null
  clinicalResults?: readonly ClinicalResult[]
  suggestions?: readonly Suggestion[]
}

export interface ExecutionDocument {
  id: string
  filename: string
  pdfUrl: string
  authorization?: string
  onUnauthorized?: () => void
}

export interface ExecutionIssue {
  code: string
  message: string
  stage?: "documental" | "clinica" | "preparacion"
  variableOrdinal?: number
  diagnosticId?: string
  diagnosticCode?: string
  effect?: string
  documentId?: string
  filename?: string
  page?: number | null
}

export type InputSource = { kind: "pdf"; file: File } | { kind: "texto"; text: string }

export type ExecutionInput = (
  | { exampleId: string; files?: never; text?: never; sources?: never }
  | { files: readonly File[]; exampleId?: never; text?: never; sources?: never }
  | { text: string; exampleId?: never; files?: never; sources?: never }
  | { sources: readonly InputSource[]; exampleId?: never; files?: never; text?: never }
) & {
  singlePatient: boolean
  fieldIds: readonly string[]
}

export interface ExecutionTextBlock {
  id: string
  read(signal: AbortSignal): Promise<string>
}

export interface ExecutionSource {
  id: string
  kind: "pdf" | "texto"
  label: string
  available: boolean
  textBlock?: ExecutionTextBlock
}

export interface ExecutionResult {
  sources?: readonly ExecutionSource[]
  textBlock?: ExecutionTextBlock
  documents: readonly ExecutionDocument[]
  fields: readonly ResultField[]
  revision?: RemoteReview
  csvExport?: CsvExport
  researchCsv?: ResearchCsvExport
  redcapUpdate?: RedcapUpdate
  reviewFixture?: string
  issues?: readonly ExecutionIssue[]
  expiresAt?: number
}

export interface ExecutionService {
  examples: readonly Example[]
  settings?: SettingsService
  catalog?(): PresentationCatalog | undefined
  connect?(): Promise<readonly Example[]>
  close?(): Promise<void>
  leave?(): void
  describeField?(result: ExecutionResult, review: ReviewState, field: ResultField): FieldReview
  review?(result: ExecutionResult, review: ReviewState, command: ReviewCommand): ReviewResponse
  run(input: ExecutionInput, onProgress?: (message: string) => void, onSessionLost?: () => void,
    signal?: AbortSignal): Promise<ExecutionResult>
}
