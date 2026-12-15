export type RedcapState = "no_autorizada" | "bloqueada" | "sin_cambios" | "pendiente_confirmacion" |
  "enviada_pendiente_verificacion" | "verificada" | "discrepancia" | "resultado_incierto" | "fallida"

export type RedcapOperationKind = "actualizacion" | "alta"
export type ContextKey = "identity" | "record" | "event" | "instrument" | "instance"
export type RedcapContext = Partial<Record<ContextKey, string>>

export interface RedcapOperation {
  id: string | null
  version: number | null
  reviewVersion: number | null
  context: RedcapContext | null
  operation: RedcapOperationKind
  destination: string | null
  payload: Record<string, string> | null
  recordId: string | null
  state: RedcapState
  checking: boolean
  code: string | null
  message: string | null
  diff: { column: string; kind: "igual" | "relleno" | "conflicto" | "desconocido"; previous: string | null; proposed: string }[]
  exclusions: { fieldId: string; optionCode: string | null; reason: string }[]
  observations: { column: string; matches: boolean | null; value: string | null }[]
}

export interface RedcapAvailability {
  available: boolean
  reason: string | null
  message: string | null
  version: number
  destination: string | null
  contextFields: { key: ContextKey; required: boolean }[]
  updateAvailable: boolean
  creation: { idStrategy: "explicit" | "auto"; event: string | null } | null
  operations: RedcapOperation[]
}

export interface RedcapUpdate {
  status(signal: AbortSignal): Promise<RedcapAvailability>
  preview(input: { expectedVersion: number; context: RedcapContext; identityConfirmed: boolean; operation: RedcapOperationKind },
    signal: AbortSignal): Promise<RedcapOperation>
  confirm(id: string, version: number, conflicts: string[], signal: AbortSignal): Promise<RedcapOperation>
  operation(id: string, signal: AbortSignal): Promise<RedcapOperation>
  reconcile(id: string, signal: AbortSignal): Promise<RedcapOperation>
}
