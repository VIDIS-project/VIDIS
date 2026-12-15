import type { ExecutionResult, ResultField } from "../execution/service"
import { optionLabels, originalOptionStates } from "./types"
import type { FieldReview, ReviewCommand, ReviewResponse, ReviewState, ReviewValue } from "./types"

function validDate(value: string) {
  const match = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(value)
  if (!match) return false
  const [, day, month, year] = match.map(Number)
  if (year < 1 || month < 1 || month > 12 || day < 1) return false
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  return day <= [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
}

function describeValue(field: ResultField, value: ReviewValue): string | null {
  const editor = field.editor
  if (!editor) return null
  const choices: Record<string, string | undefined> = editor.options ?? {}
  if (editor.kind === "dropdown" && typeof value === "number") return choices[value] ?? null
  if (editor.kind === "checkbox" && value !== null && typeof value === "object" && !Array.isArray(value)) {
    const codes = Object.keys(choices)
    if (Object.keys(value).length !== codes.length ||
      codes.some(code => !Object.hasOwn(value, code) || !Object.hasOwn(optionLabels, value[code]))) return null
    return codes.map(code => `${choices[code]}: ${optionLabels[value[code]]}`).join(" · ")
  }
  if (editor.kind === "date_dmy" && typeof value === "string" && validDate(value)) return value
  return null
}

function sameValue(previous: ReviewValue, current: ReviewValue) {
  if (previous === current) return true
  if (previous === null || current === null || typeof previous !== "object" || typeof current !== "object") return false
  const codes = Object.keys(previous)
  return codes.length === Object.keys(current).length &&
    codes.every(code => Object.hasOwn(current, code) && previous[code] === current[code])
}

export function changeLocalReview(
  result: ExecutionResult, review: ReviewState, command: ReviewCommand,
  actor = "Revisor local", dependencyFor?: (id: string) => string | undefined,
): ReviewResponse {
  if (command.kind === "confirm_suggestion") return { error: "La sugerencia requiere revisión en el servidor." }
  const field = result.fields.find(item => item.id === command.fieldId)
  if (!field) return { error: "La variable no pertenece a esta ejecución." }

  const previous = review.decisions.find(decision => decision.fieldId === field.id)
  const version = review.version + 1
  let decisions = review.decisions.filter(decision => decision.fieldId !== field.id)

  if (command.kind === "undo") {
    if (!previous) return { review }
  } else {
    const originalValue = field.value
    const originalOptions = originalOptionStates(field)
    const kind = command.kind === "accept" && originalValue === null ? "leave_empty" : command.kind
    const assignsValue = kind === "accept" || kind === "correct"
    const originalScalar = typeof originalValue === "string" || typeof originalValue === "number" ? originalValue : null
    const value = command.kind === "correct" ? command.value :
      kind === "accept" ? originalOptions ?? originalScalar : null
    const displayValue = assignsValue ? describeValue(field, value) : null
    if (assignsValue && displayValue === null) {
      return { error: field.editor?.kind === "date_dmy" ?
        "Introduce una fecha de calendario válida." : "El valor no está permitido por la configuración sintética." }
    }

    if (previous?.kind === kind && sameValue(previous.value, value)) return { review }

    decisions.push({
      fieldId: field.id, kind, originalValue, originalOptions,
      originalClinicalState: field.clinicalState, originalPreparationState: field.preparationState,
      value, displayValue, source: "humana", actor,
      decidedAt: new Date().toISOString(), version,
    })
  }

  const invalidated = new Set(review.invalidated.filter(id => id !== field.id))
  decisions = decisions.filter(decision => {
    const dependency = dependencyFor?.(decision.fieldId)
    if ((decision.kind !== "accept" && decision.kind !== "correct") || dependency !== field.id) return true
    invalidated.add(decision.fieldId)
    return false
  })
  return { review: { version, decisions, invalidated: [...invalidated] } }
}

export function decisionState(review: ReviewState, fieldId: string): FieldReview["state"] {
  const decision = review.decisions.find(item => item.fieldId === fieldId)
  const states = { accept: "accepted", correct: "corrected", reject: "rejected", leave_empty: "empty" } as const
  return decision ? states[decision.kind] : "pending"
}
