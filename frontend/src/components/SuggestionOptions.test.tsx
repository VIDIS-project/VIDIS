import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { emptyReview } from "../review/types"
import type { ResultField } from "../execution/service"
import type { Decision } from "../review/contract"
import { SuggestionOptions } from "./SuggestionOptions"

afterEach(cleanup)

const options = { "1": "Cirugía", "2": "Radioterapia", "3": "Quimioterapia", "4": "Inmunoterapia" }
const blocks = ["Administración documentada:", "Se realizó el tratamiento."].map((fragmento, index) => ({
  documento_id: "D1", archivo: "sintetico.pdf", pagina: 1, bloque_id: `B${index + 1}`, fragmento,
}))
const field = {
  id: "tratamiento",
  editor: { kind: "checkbox", options },
  suggestions: ["Cirugía", "Radioterapia"].map((displayValue, index) => ({
    resultId: "C1", mentionId: `M${index + 1}`, value: index + 1, displayValue,
    optionState: "marcada", evidence: [], reviewRequired: true, sourceBlocks: blocks,
  })),
} satisfies Pick<ResultField, "id" | "editor" | "suggestions">

const result = () => ({ changed: true, review: emptyReview }) as const

test("preselecciona la IA y confirma Sí, No y Sin determinar en una operación", async () => {
  const onReview = vi.fn(result)
  const onEvidence = vi.fn()
  const user = userEvent.setup()
  render(<SuggestionOptions field={field} canConfirm blocked={false}
    multipleDocuments={false} onEvidence={onEvidence} onReview={onReview} />)
  const surgery = within(screen.getByRole("group", { name: /Cirugía/ }))
  const radio = within(screen.getByRole("group", { name: /Radioterapia/ }))
  expect((surgery.getByRole("radio", { name: "Sí" }) as HTMLInputElement).checked).toBe(true)
  expect((radio.getByRole("radio", { name: "Sí" }) as HTMLInputElement).checked).toBe(true)
  expect(screen.getAllByRole("button", { name: /Abrir PDF/ })).toHaveLength(1)
  await user.click(screen.getByRole("button", { name: /Abrir PDF/ }))
  expect(onEvidence).toHaveBeenCalledWith(blocks[0], [blocks[1]])
  expect(onReview).not.toHaveBeenCalled()
  await user.click(radio.getByRole("radio", { name: "No" }))
  await user.click(screen.getByRole("button", { name: "Confirmar revisión" }))
  expect(onReview).toHaveBeenCalledExactlyOnceWith({
    fieldId: "tratamiento", kind: "correct",
    value: { "1": "si", "2": "no", "3": "sin_determinar", "4": "sin_determinar" },
    suggestionOrigins: [{ resultId: "C1", mentionId: "M1" }],
  })
})

test("usa radios para una lista corta y permite elegir un valor omitido por la IA", async () => {
  const onReview = vi.fn(result)
  const user = userEvent.setup()
  render(<SuggestionOptions field={{ ...field, editor: { kind: "dropdown", options } }} canConfirm
    blocked={false} multipleDocuments={false} onEvidence={vi.fn()} onReview={onReview} />)
  expect(screen.getByRole<HTMLInputElement>("radio", { name: /Cirugía/ }).checked).toBe(false)
  await user.click(screen.getByRole("radio", { name: "Inmunoterapia" }))
  await user.click(screen.getByRole("button", { name: "Confirmar revisión" }))
  expect(onReview).toHaveBeenCalledExactlyOnceWith({
    fieldId: "tratamiento", kind: "correct", value: "4", suggestionOrigins: [],
  })
})

test("usa un desplegable para una lista larga incluso si el campo es radio", () => {
  render(<SuggestionOptions field={{ ...field, editor: { kind: "radio", options: { ...options, "5": "E", "6": "F" } } }}
    canConfirm blocked={false} multipleDocuments={false} onEvidence={vi.fn()} />)
  expect(screen.getByRole<HTMLSelectElement>("combobox", { name: "Valor del campo" }).value).toBe("")
  expect(screen.getByRole("option", { name: "F" })).toBeTruthy()
})

test("tras guardar muestra solo lo decidido y permite editar o deshacer", async () => {
  const decision: Decision = {
    fieldId: field.id, kind: "correct", version: 1, source: "humana", actor: "revisora", decidedAt: "2026-01-01",
    originalValue: null, displayValue: "Cirugía",
    value: { kind: "checkbox", options: { "1": "si", "2": "no", "3": "sin_determinar", "4": "sin_determinar" } },
    originalOrigins: [], suggestionOrigins: [{ resultId: "C1", mentionId: "M1" }],
  }
  const user = userEvent.setup()
  const onReview = vi.fn(result)
  render(<SuggestionOptions field={field} decision={decision} canConfirm blocked={false}
    multipleDocuments={false} onEvidence={vi.fn()} onReview={onReview} />)
  expect(screen.queryByRole("radio")).toBeNull()
  expect(screen.queryByRole("button", { name: "Confirmar revisión" })).toBeNull()
  await user.click(screen.getByRole("button", { name: "Editar" }))
  expect(within(screen.getByRole("group", { name: /Radioterapia/ })).getByRole<HTMLInputElement>("radio", { name: "No" }).checked).toBe(true)
  await user.click(screen.getByRole("button", { name: "Deshacer" }))
  expect(onReview).toHaveBeenCalledExactlyOnceWith({ fieldId: field.id, kind: "undo" })
})


test("conserva una opción automática junto con el borrador asistido", () => {
  render(<SuggestionOptions field={{ ...field, options: [{ code: "3", label: "Quimioterapia", state: "marcada" }] }}
    canConfirm blocked={false} multipleDocuments={false} onEvidence={vi.fn()} />)
  const automatic = within(screen.getByRole("group", { name: /Quimioterapia/ }))
  expect(automatic.getByRole<HTMLInputElement>("radio", { name: "Sí" }).checked).toBe(true)
})
