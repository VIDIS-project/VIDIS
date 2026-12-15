export type CsvOperation = "actualizacion" | "alta"

export interface CsvAvailability {
  available: boolean
  reason: string | null
  message: string | null
  version: number
  destination: string | null
  format: string | null
  operations: CsvOperation[]
  contextFields: { key: string; column: string }[]
}

export interface CsvPreviewInput {
  expectedVersion: number
  operation: CsvOperation
  context: Record<string, string>
  identityConfirmed: boolean
}

export interface CsvPreview {
  previewId: string
  version: number
  destination: string
  format: string
  operation: CsvOperation
  csv: string
}

export interface CsvExport {
  status(signal: AbortSignal): Promise<CsvAvailability>
  preview(input: CsvPreviewInput, signal: AbortSignal): Promise<CsvPreview>
  download(previewId: string, signal: AbortSignal): Promise<Blob>
}

export type ResearchCsvPreview = Pick<CsvPreview, "previewId" | "version" | "csv">

export interface ResearchCsvExport {
  preview(version: number, signal: AbortSignal): Promise<ResearchCsvPreview>
  download(previewId: string, signal: AbortSignal): Promise<Blob>
}

export function saveCsv(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
