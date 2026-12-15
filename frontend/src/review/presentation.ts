import type { ExecutionResult, ExecutionService, ResultField } from "../execution/service"
import type { Decision, ReviewCommand as HttpCommand, ReviewSnapshot, Value } from "./contract"
import type { FieldReview, ReviewCommand, ReviewDecision, ReviewState } from "./types"

export type ReviewView = ReviewState | ReviewSnapshot
export type DisplayDecision = ReviewDecision | Decision

export type ReviewActionResult = { review: ReviewView; changed: boolean } | { error: string }
export type ApplyReview = (command: ReviewCommand) => ReviewActionResult | Promise<ReviewActionResult>

export function isServerReview(review: ReviewView): review is ReviewSnapshot {
  return "schemaVersion" in review
}

export function invalidated(review: ReviewView, fieldId: string): boolean {
  return isServerReview(review) ? review.fields.some(field => field.fieldId === fieldId && field.invalidation !== null) :
    review.invalidated.includes(fieldId)
}

export function describeReview(result: ExecutionResult, review: ReviewView, field: ResultField,
  describeDemo?: ExecutionService["describeField"]): FieldReview {
  if (!isServerReview(review)) return describeDemo!(result, review, field)
  const status = review.fields.find(item => item.fieldId === field.id)!
  const labels = { pendiente: "pending", excluida: "excluded", proponible: "proposable" } as const
  return { state: status.state, incorporation: labels[status.incorporation.state], note: status.incorporation.reason }
}

export function httpCommand(command: ReviewCommand, field: ResultField, expectedVersion: number): HttpCommand | undefined {
  const { fieldId } = command
  if (command.kind === "confirm_suggestion") return { ...command, expectedVersion }
  if (command.kind !== "correct") return { fieldId, kind: command.kind, expectedVersion }
  const editor = field.editor?.kind
  const draft = command.value
  let value: Value
  if (editor === "checkbox" && draft !== null && typeof draft === "object") {
    value = { kind: "checkbox", options: draft }
  } else if (typeof draft === "string" || typeof draft === "number") {
    if (editor === "yesno" || editor === "dropdown" || editor === "radio") value = { kind: "code", value: String(draft) }
    else if (editor === "date_dmy" || editor === "number" || editor === "text") value = { kind: editor, value: String(draft) }
    else return
  } else return
  return { fieldId, kind: command.kind, value, expectedVersion,
    ...(command.suggestionOrigins?.length ? { suggestionOrigins: command.suggestionOrigins } : {}) }
}
