import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { ExampleForm } from "../components/ExampleForm"
import { demoCatalog } from "../variables/catalog"

vi.mock("../viewer/pdf-engine", () => ({ inspectPdfPages: async () => 1 }))
afterEach(cleanup)

test("mantiene el orden de PDF y textos hasta confirmar la extracción", async () => {
  const onRun = vi.fn()
  const user = userEvent.setup()
  const {container} = render(<ExampleForm examples={[]} simulated={false} onRun={onRun} catalog={{
    ...demoCatalog, text: { maxCodePoints: 8000, inferenceMaxCodePoints: 8000 },
    collection: { maxNotes: 4, maxNoteCodePoints: 8000, maxTotalCodePoints: 8000 },
  }} />)
  const input = container.querySelector<HTMLInputElement>('input[type="file"]')!
  const addPdf = async (label: string) => {
    await user.upload(input, new File(["%PDF"], label, {type: "application/pdf"}))
    await screen.findByText(label)
  }
  await addPdf("primero.pdf")
  const editor = screen.getByRole("textbox", { name: "Texto pegado" })
  await user.type(editor, "Nota A")
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Iniciar extracción" }).disabled).toBe(true)
  await user.click(screen.getByRole("button", { name: "Añadir texto" }))
  await addPdf("segundo.pdf")
  const list = screen.getByRole("list", { name: "Fuentes documentales" })
  const names = () => within(list).getAllByRole("listitem").map(row => row.textContent)
  expect(names()).toEqual([expect.stringContaining("primero.pdf"), expect.stringContaining("Nota A"),
    expect.stringContaining("segundo.pdf")])
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(within(list).getByRole("button", { name: /Editar texto/ }))
  await user.type(editor, " modificada")
  await user.click(screen.getByRole("button", { name: "Cancelar edición" }))
  expect(names()[1]).toContain("Nota A")
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: /único paciente/ }).checked).toBe(true)
  await user.click(within(list).getByRole("button", { name: /Editar texto/ }))
  await user.type(editor, " modificada")
  await user.click(screen.getByRole("button", { name: "Guardar cambios" }))
  expect(names()[1]).toContain("Nota A modificada")
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: /único paciente/ }).checked).toBe(false)
  await user.type(editor, "Nota para quitar")
  await user.click(screen.getByRole("button", { name: "Añadir texto" }))
  await user.click(within(list).getByRole("button", { name: "Quitar texto de la fuente 4" }))
  await user.click(within(list).getByRole("button", { name: "Confirmar eliminación" }))
  expect(names()).toHaveLength(3)
  expect(onRun).not.toHaveBeenCalled()
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))
  expect(onRun).toHaveBeenCalledWith(expect.objectContaining({ sources: [
    {kind: "pdf", file: expect.objectContaining({name: "primero.pdf"})},
    {kind: "texto", text: "Nota A modificada"},
    {kind: "pdf", file: expect.objectContaining({name: "segundo.pdf"})},
  ] }))
})
