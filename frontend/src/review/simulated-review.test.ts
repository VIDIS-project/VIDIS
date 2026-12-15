import { expect, test } from "vitest"
import { simulatedService } from "../execution/simulated-service"
import { fieldReview } from "./simulated-review"
import { emptyReview, type ReviewCommand, type ReviewState } from "./types"

const dateId = "fecha_ultimo_seguimiento_l"
const tumorId = "tipo_tumor1"
const treatmentId = "tipo_de_tratamiento1"

function run(exampleId: string) {
  return simulatedService.run({ exampleId, singlePatient: true, fieldIds: [dateId, tumorId, treatmentId] })
}

function apply(result: Awaited<ReturnType<typeof run>>, review: ReviewState, command: ReviewCommand) {
  const response = simulatedService.review(result, review, command)
  if ("error" in response) throw new Error(response.error)
  return response.review
}

test("revalida calendario, conserva el dato original y atribuye la corrección al investigador", async () => {
  const result = await run("consulta")
  const original = JSON.stringify(result)
  const correction = { fieldId: dateId, kind: "correct" } as const
  expect(simulatedService.review(result, emptyReview, { ...correction, value: "31/02/2000" })).toEqual({
    error: "Introduce una fecha de calendario válida.",
  })
  const review = apply(result, emptyReview, { ...correction, value: "29/02/2000" })
  expect(review.decisions).toMatchObject([{
    kind: "correct", originalValue: null, originalClinicalState: "ambiguo_o_insuficiente",
    originalPreparationState: "sin_dato", value: "29/02/2000",
    source: "humana", actor: "Investigador de la demo", decidedAt: expect.any(String), version: 1,
  }])
  expect(JSON.stringify(result)).toBe(original)
  expect(fieldReview(result, review, result.fields.find(field => field.id === dateId)!)).toMatchObject({
    state: "corrected", incorporation: "pending",
  })
})

test("revalida códigos y opciones y excluye la selección múltiple según la regla ficticia", async () => {
  const result = await run("seguimiento")
  expect(simulatedService.review(result, emptyReview, {
    fieldId: tumorId, kind: "correct", value: 555,
  })).toHaveProperty("error")
  const originalOptions = { "1": "sin_determinar", "2": "si", "3": "sin_determinar", "4": "sin_determinar" } as const
  const correctedOptions = { ...originalOptions, "1": "no", "3": "si" } as const
  expect(simulatedService.review(result, emptyReview, {
    fieldId: treatmentId, kind: "correct", value: { "2": "si" },
  })).toHaveProperty("error")
  expect(simulatedService.review(result, emptyReview, {
    fieldId: treatmentId, kind: "correct", value: { ...correctedOptions, "4": "desconocido" },
  } as unknown as ReviewCommand)).toHaveProperty("error")
  expect(simulatedService.review(result, emptyReview, {
    fieldId: treatmentId, kind: "correct",
    value: { "1": "no", "2": "si", "3": "si", "999": "sin_determinar" },
  })).toHaveProperty("error")
  const accepted = apply(result, emptyReview, { fieldId: treatmentId, kind: "accept" })
  expect(accepted.decisions).toMatchObject([{ originalValue: [2], originalOptions, value: originalOptions }])
  const review = apply(result, accepted, { fieldId: treatmentId, kind: "correct", value: correctedOptions })
  const treatment = result.fields.find(field => field.id === treatmentId)!
  expect(treatment.value).toEqual([2])
  expect(treatment.options?.[0]?.state).toBe("indeterminada")
  expect(review.decisions).toMatchObject([{
    kind: "correct", originalValue: [2], originalOptions, value: correctedOptions, source: "humana", version: 2,
  }])
  expect(fieldReview(result, review, treatment)).toMatchObject({ state: "corrected", incorporation: "excluded" })
  const repeated = apply(result, review, {
    fieldId: treatmentId, kind: "correct", value: { ...correctedOptions },
  })
  expect(repeated).toBe(review)
  const undone = apply(result, review, { fieldId: treatmentId, kind: "undo" })
  expect(undone.decisions).toEqual([])
})

test("el subconjunto proponible exige la regla explícita, respaldo y aceptación humana vigente", async () => {
  const result = await run("seguimiento")
  const tumor = result.fields.find(field => field.id === tumorId)!
  const date = result.fields.find(field => field.id === dateId)!
  const treatment = result.fields.find(field => field.id === treatmentId)!
  expect(fieldReview(result, emptyReview, tumor).incorporation).toBe("pending")
  const earlyReview = apply(result, emptyReview, { fieldId: dateId, kind: "accept" })
  expect(fieldReview(result, earlyReview, date)).toMatchObject({ state: "accepted", incorporation: "pending" })
  let review = apply(result, earlyReview, { fieldId: tumorId, kind: "accept" })
  expect(review.invalidated).toEqual([dateId])
  review = apply(result, review, { fieldId: dateId, kind: "accept" })
  review = apply(result, review, { fieldId: treatmentId, kind: "accept" })
  expect(fieldReview(result, review, date).incorporation).toBe("proposable")
  expect(apply(result, review, { fieldId: tumorId, kind: "accept" })).toBe(review)
  expect(fieldReview(result, review, date).incorporation).toBe("proposable")
  expect(fieldReview(result, review, treatment).incorporation).toBe("excluded")
  review = apply(result, review, { fieldId: tumorId, kind: "correct", value: 2 })
  expect(review.invalidated).toEqual([dateId])
  expect(fieldReview(result, review, date)).toMatchObject({ state: "pending", incorporation: "pending" })
  expect(fieldReview(result, review, tumor)).toMatchObject({ state: "corrected", incorporation: "pending" })
  review = apply(result, review, { fieldId: dateId, kind: "accept" })
  expect(fieldReview(result, review, date)).toMatchObject({ state: "accepted", incorporation: "pending" })
})

test("repetir un rechazo mantiene la misma revisión y el estado excluido", async () => {
  const result = await run("consulta")
  const command = { fieldId: dateId, kind: "reject" } as const
  const rejected = apply(result, emptyReview, command)
  expect(apply(result, rejected, command)).toBe(rejected)
  expect(fieldReview(result, rejected, result.fields.find(field => field.id === dateId)!)).toEqual({
    state: "rejected", incorporation: "excluded",
  })
})

test("acepta un valor ambiguo que pasa la revalidación sin convertirlo en evidencia suficiente", async () => {
  const pilot = await run("seguimiento")
  const tumor = { ...pilot.fields.find(field => field.id === tumorId)!, clinicalState: "ambiguo_o_insuficiente" as const }
  const result = { ...pilot, fields: [tumor] }
  const review = apply(result, emptyReview, { fieldId: tumorId, kind: "accept" })
  expect(review.decisions).toMatchObject([{
    kind: "accept", originalValue: 1, originalClinicalState: "ambiguo_o_insuficiente", value: 1, source: "humana",
  }])
  expect(fieldReview(result, review, tumor)).toMatchObject({ state: "accepted", incorporation: "pending" })
  const invalid = { ...result, fields: [{ ...tumor, value: 555 }] }
  expect(simulatedService.review(invalid, emptyReview, { fieldId: tumorId, kind: "accept" })).toHaveProperty("error")
})

test("confirma un vacío sin crear una asignación y mantiene esa decisión al cambiar una dependencia", async () => {
  const pilot = await run("seguimiento")
  const date = { ...pilot.fields.find(field => field.id === dateId)!, value: null, displayValue: null, preparationState: "sin_dato" as const }
  const tumor = pilot.fields.find(field => field.id === tumorId)!
  const result = { ...pilot, fields: [tumor, date] }
  const empty = apply(result, emptyReview, { fieldId: dateId, kind: "accept" })
  expect(empty.decisions).toMatchObject([{ kind: "leave_empty", originalValue: null, value: null, source: "humana" }])
  expect(apply(result, empty, { fieldId: dateId, kind: "accept" })).toBe(empty)
  const review = apply(result, empty, { fieldId: tumorId, kind: "accept" })
  expect(fieldReview(result, review, date)).toEqual({ state: "empty", incorporation: "excluded" })
  expect(review.invalidated).toEqual([])
})
