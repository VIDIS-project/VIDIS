import type { ResultField } from "../execution/service"

export const optionLabels = {
  si: "Sí",
  no: "No",
  sin_determinar: "Sin determinar",
} as const

export type OptionState = keyof typeof optionLabels
export type OptionStates = Readonly<Record<string, OptionState>>
export type ReviewValue = string | number | OptionStates | null
export type ReviewKind = "accept" | "correct" | "reject" | "leave_empty"

export function originalOptionStates(field: Pick<ResultField, "options">): OptionStates | undefined {
  return field.options ? Object.fromEntries(field.options.map(option => [
    option.code, option.state === "marcada" ? "si" : option.state === "no_marcada" ? "no" : "sin_determinar",
  ])) : undefined
}

export type ReviewCommand = { fieldId: string } & (
  | { kind: "undo" | "accept" | "reject" | "leave_empty" }
  | { kind: "confirm_suggestion"; suggestionOrigin: { resultId: string; mentionId: string } }
  | { kind: "confirm_suggestion"; suggestionOrigins: { resultId: string; mentionId: string }[] }
  | { kind: "correct"; value: ReviewValue; suggestionOrigins?: { resultId: string; mentionId: string }[] }
)

export interface ReviewDecision {
  fieldId: string
  kind: ReviewKind
  originalValue: ResultField["value"]
  originalOptions?: OptionStates
  originalClinicalState: ResultField["clinicalState"]
  originalPreparationState: ResultField["preparationState"]
  value: ReviewValue
  displayValue: string | null
  source: "humana"
  actor: string
  decidedAt: string
  version: number
}

export interface ReviewState {
  version: number
  decisions: readonly ReviewDecision[]
  invalidated: readonly string[]
}

export const emptyReview: ReviewState = { version: 0, decisions: [], invalidated: [] }

export type ReviewResponse = { review: ReviewState } | { error: string }

export interface FieldReview {
  state: "pending" | "accepted" | "corrected" | "rejected" | "empty"
  incorporation: "pending" | "proposable" | "excluded"
  note?: string
  value?: string
}
