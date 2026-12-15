import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "./App"
import { simulatedService } from "./execution/simulated-service"
import { catalogGroups } from "./variables/catalog"

vi.mock("./viewer/pdf-engine", () => ({
  loadPdf: () => ({ promise: new Promise(() => {}), destroy: async () => {} }),
}))

afterEach(cleanup)

test("explica el bloqueo si falta declarar un paciente único", async () => {
  const user = userEvent.setup()
  render(<App service={simulatedService} />)
  await user.click(screen.getByRole("button", { name: "Iniciar simulación" }))
  expect(screen.getByRole("alert").textContent).toContain("Confirma que el documento corresponde a un único paciente.")
  expect(screen.queryByRole("heading", { name: "Resultados de extracción" })).toBeNull()
})

test.each([
  ["seguimiento", "12/05/2024", "Respaldado", "El último seguimiento de la primera línea fue el 12/05/2024."],
  ["consulta", "Sin propuesta", "Ambiguo o insuficiente", "Última consulta el 12/05/2024."],
])("recorre el caso de %s y elimina la ejecución al cerrar", async (example, value, state, quote) => {
  const user = userEvent.setup()
  render(<App service={simulatedService} />)
  if (example === "consulta") await user.click(screen.getByRole("radio", { name: /Consulta genérica/ }))
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar simulación" }))
  expect(screen.getByRole("status").textContent).toContain("Preparando los resultados del ejemplo")
  await screen.findByRole("heading", { name: "Resultados de extracción" })
  const tumor = within(screen.getByRole("article", { name: /309/ }))
  const treatment = within(screen.getByRole("article", { name: /342/ }))
  const followup = within(screen.getByRole("article", { name: /367/ }))
  expect(tumor.getByText("Sólido")).toBeTruthy()
  expect(treatment.getByText("Quimioterapia", { selector: "p" })).toBeTruthy()
  expect(followup.getByText(value)).toBeTruthy()
  expect(followup.getByText(state)).toBeTruthy()
  expect(followup.getByText(quote)).toBeTruthy()
  expect(followup.getByText("Pendiente de incorporación")).toBeTruthy()
  expect(followup.getByText("Por revisar")).toBeTruthy()
  await user.click(followup.getByRole("button", { name: /Seleccionar variable/ }))
  const viewer = screen.getByRole("region", { name: "Visor PDF" })
  const evidence = followup.getByRole("button", { name: /Abrir evidencia.*página 1/ })
  expect(evidence.getAttribute("aria-pressed")).toBe("true")
  await user.click(evidence)
  expect(evidence.getAttribute("aria-pressed")).toBe("true")
  expect(within(viewer).queryByText(quote)).toBeNull()
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  expect(screen.getByRole("heading", { name: "Resumen de ejecución" })).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  expect(screen.getByRole("heading", { name: "Resultados de extracción" })).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  expect(screen.getByRole("heading", { name: "Nueva extracción" })).toBeTruthy()
  expect(screen.queryByText(quote)).toBeNull()
  expect((screen.getByRole("checkbox", { name: /único paciente/ }) as HTMLInputElement).checked).toBe(false)
})

test("selecciona por formulario e individualmente y procesa solo los campos solicitados", async () => {
  const user = userEvent.setup()
  render(<App service={simulatedService} />)
  expect(screen.getByText("3 campos seleccionados")).toBeTruthy()
  await user.click(screen.getByRole("checkbox", { name: "Seleccionar todos los campos disponibles" }))
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  expect((screen.getByRole("button", { name: "Iniciar simulación" }) as HTMLButtonElement).disabled).toBe(true)
  await user.click(screen.getByRole("checkbox", { name: "Seleccionar campos disponibles de Tratamiento del Tumor" }))
  expect(screen.getByText("2 campos seleccionados")).toBeTruthy()
  await user.click(screen.getByText("Tratamiento del Tumor", { exact: true }))
  await user.click(screen.getByRole("checkbox", { name: /367/ }))
  expect(screen.getByText("1 campo seleccionado")).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Iniciar simulación" }))
  const variables = await screen.findByRole("region", { name: "Variables extraídas" })
  expect(within(variables).getAllByRole("article")).toHaveLength(1)
  expect(within(variables).getByRole("article", { name: /342/ })).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  expect(screen.getByText("Campos evaluados").parentElement?.textContent).toBe("Campos evaluados1")
})

test("busca por identificador y etiqueta sin alterar la selección", async () => {
  const user = userEvent.setup()
  render(<App service={simulatedService} />)
  const search = screen.getByRole("searchbox", { name: "Buscar variables" })
  await user.type(search, "fecha_ultimo_seguimiento_l_2")
  const unavailable = screen.getByRole("checkbox", { name: /373.*Todavía no disponible/ }) as HTMLInputElement
  expect(unavailable.disabled).toBe(true)
  expect(screen.queryByRole("checkbox", { name: /309/ })).toBeNull()
  expect(screen.getByText("3 campos seleccionados")).toBeTruthy()
  await user.clear(search)
  await user.type(search, "fecha ultimo seguimiento linea 1")
  expect(screen.getByRole("checkbox", { name: /367/ })).toBeTruthy()
  await user.clear(search)
  await user.type(search, "sin coincidencias xyz")
  expect(screen.getByText("No hay variables que coincidan con la búsqueda.")).toBeTruthy()
})

test("el catálogo conserva 75 identificadores y habilita únicamente las filas del piloto", () => {
  const fields = catalogGroups.flatMap(group => group.fields)
  expect(fields).toHaveLength(75)
  expect(new Set(fields.map(field => field.id)).size).toBe(75)
  expect(fields.filter(field => field.available).map(field => field.row)).toEqual([309, 342, 367])
})

test("el servicio rechaza selecciones vacías o fuera del piloto", async () => {
  const input = { exampleId: "seguimiento", singlePatient: true }
  await expect(simulatedService.run({ ...input, fieldIds: [] })).rejects.toThrow(/Selección vacía/)
  await expect(simulatedService.run({ ...input, fieldIds: ["tipo_tumor1", "sexo"] })).rejects.toThrow(/fuera del piloto/)
})

test("el servicio conserva códigos, estados de opciones y etiquetas de presentación", async () => {
  const result = await simulatedService.run({
    exampleId: "seguimiento",
    singlePatient: true,
    fieldIds: ["tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"],
  })
  expect(result.fields).toMatchObject([
    { id: "tipo_tumor1", value: 1, displayValue: "Sólido" },
    {
      id: "tipo_de_tratamiento1",
      value: [2],
      displayValue: "Quimioterapia",
      options: [
        { code: "1", label: "Cirugía", state: "indeterminada" },
        { code: "2", label: "Quimioterapia", state: "marcada" },
        { code: "3", label: "Radioterapia", state: "indeterminada" },
        { code: "4", label: "Inmunoterapia", state: "indeterminada" },
      ],
    },
    { id: "fecha_ultimo_seguimiento_l", value: "12/05/2024", displayValue: "12/05/2024" },
  ])
})

test("cada evidencia del subconjunto solicitado remite al PDF y a la identidad del documento de la ejecución", async () => {
  const result = await simulatedService.run({
    exampleId: "consulta",
    singlePatient: true,
    fieldIds: ["fecha_ultimo_seguimiento_l"],
  })
  expect(result).toHaveProperty("documents", [{
    id: "D1",
    filename: "onco_digital_consulta.pdf",
    pdfUrl: expect.stringContaining(".pdf"),
  }])
  expect(result.fields).toMatchObject([{
    value: null,
    displayValue: null,
    evidence: [{ documento_id: "D1", archivo: "onco_digital_consulta.pdf", pagina: 1 }],
  }])
})
