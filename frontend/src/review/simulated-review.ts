import type { ExecutionResult, ResultField } from "../execution/service"
import { incorporationFixtures, type IncorporationRule } from "./fixtures"
import { changeLocalReview, decisionState } from "./local-review"
import type { FieldReview, ReviewCommand, ReviewDecision, ReviewState } from "./types"

function ruleFor(result: ExecutionResult, fieldId: string) {
  return incorporationFixtures[result.reviewFixture ?? ""]?.[fieldId]
}

function satisfies(rule: IncorporationRule, decisions: readonly ReviewDecision[]) {
  const requirement = rule.requires
  return !requirement || decisions.some(decision =>
    decision.fieldId === requirement.fieldId &&
    decision.kind !== "reject" && decision.value === requirement.value)
}

export function changeReview(result: ExecutionResult, review: ReviewState, command: ReviewCommand) {
  return changeLocalReview(result, review, command, "Investigador de la demo",
    fieldId => ruleFor(result, fieldId)?.requires?.fieldId)
}

export function fieldReview(result: ExecutionResult, review: ReviewState, field: ResultField): FieldReview {
  const decision = review.decisions.find(item => item.fieldId === field.id)
  const state = decisionState(review, field.id)
  const rule = ruleFor(result, field.id)
  if (state === "rejected" || state === "empty") return { state, incorporation: "excluded" }
  if (rule?.mode === "exclude") {
    return { state, incorporation: "excluded", note: "Excluida por la regla sintética de la demo." }
  }
  const requirement = rule?.requires
  if (rule && requirement && !satisfies(rule, review.decisions)) {
    const requiredField = result.fields.find(item => item.id === requirement.fieldId)
    const label = requiredField?.label ?? requirement.fieldId
    return { state, incorporation: "pending", note: `Regla sintética: requiere una decisión favorable en ${label} con código ${requirement.value}.` }
  }
  if (rule?.mode === "propose" && state === "corrected") {
    return { state, incorporation: "pending", note: "La regla sintética solo propone valores automáticos aceptados. La corrección humana requiere comprobar su respaldo." }
  }
  if (rule?.mode === "propose" && decision?.kind === "accept") {
    if (field.evidence.length && field.clinicalState === "respaldado" && field.preparationState === "validado") {
      return { state, incorporation: "proposable", value: decision.displayValue ?? undefined }
    }
    return { state, incorporation: "pending", note: "La aceptación no acredita por sí sola el respaldo y la preparación exigidos para incorporar." }
  }
  return { state, incorporation: "pending", note: decision && !rule ? "Sin regla sintética de incorporación para este caso." : undefined }
}
