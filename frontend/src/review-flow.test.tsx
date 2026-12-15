import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "./App"
import { simulatedService } from "./execution/simulated-service"
import type { ExecutionService } from "./execution/service"

vi.mock("./viewer/pdf-engine", () => ({
  loadPdf: () => ({ promise: new Promise(() => {}), destroy: async () => {} }),
}))
afterEach(cleanup)

async function start(example?: RegExp, service?: ExecutionService) {
  const user = userEvent.setup()
  render(<App service={service ?? simulatedService} />)
  if (example) await user.click(screen.getByRole("radio", { name: example }))
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar simulación" }))
  await screen.findByRole("heading", { name: "Resultados de extracción" })
  return user
}

const field = (row: number) => within(screen.getByRole("article", { name: new RegExp(String(row)) }))

async function decide(user: ReturnType<typeof userEvent.setup>, row: number, action: string) {
  await user.click(field(row).getByRole("button", { name: action }))
}

test("conserva decisiones entre vistas, revoca aprobaciones dependientes y confirma el cierre", async () => {
  const user = await start()
  await decide(user, 309, "Aceptar")
  expect(field(309).getByText("Aceptada")).toBeTruthy()
  expect(field(309).queryByRole("button", { name: "Aceptar" })).toBeNull()
  expect(field(309).queryByText(/Investigador de la demo/)).toBeNull()
  expect(field(342).getByRole("button", { name: /Seleccionar variable/ }).getAttribute("aria-pressed")).toBe("true")
  expect(field(342).getByRole("button", { name: /Abrir evidencia.*página 1/ }).getAttribute("aria-pressed")).toBe("true")
  await decide(user, 367, "Aceptar")
  expect(screen.getByText("2 de 3 variables revisadas")).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  const proposed = within(screen.getByRole("region", { name: "Subconjunto proponible en la simulación" }))
  expect(proposed.getByText(/Tipo tumor/)).toBeTruthy()
  expect(proposed.getByText(/Fecha último seguimiento/)).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  expect(field(367).getByText("Aceptada")).toBeTruthy()

  await user.click(field(309).getByRole("button", { name: "Corregir" }))
  await user.selectOptions(field(309).getByRole("combobox", { name: "Valor corregido" }), "2")
  await user.click(field(309).getByRole("button", { name: "Guardar decisión" }))
  expect(field(309).getByText("Leucemia").closest("details")).toBeNull()
  expect(field(309).getByText("Corrección humana")).toBeTruthy()
  expect(field(309).getByText("Sólido").closest("details")).toBeTruthy()
  expect(field(309).getByText("Tipo de tumor: sólido.")).toBeTruthy()
  expect(field(367).getByText("Decisión invalidada por un cambio en su dependencia.")).toBeTruthy()
  expect(screen.getByText("1 de 3 variables revisadas")).toBeTruthy()

  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  const dialog = within(screen.getByRole("alertdialog"))
  await user.click(dialog.getByRole("button", { name: "Seguir revisando" }))
  expect(field(309).getByText("Aceptada")).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
  expect(screen.getByRole("heading", { name: "Nueva extracción" })).toBeTruthy()
})

test("muestra la contradicción sin elegir alternativa y filtra incidencias", async () => {
  const user = await start(/Contradicción sintética/)
  expect(field(367).getByText("Contradictorio")).toBeTruthy()
  expect(field(367).getByText("Sin propuesta")).toBeTruthy()
  expect(field(367).getAllByRole("button", { name: /Abrir evidencia/ })).toHaveLength(2)
  expect(field(367).queryByRole("region", { name: "Alternativas clínicas" })).toBeNull()
  await user.selectOptions(screen.getByRole("combobox", { name: "Filtrar variables" }), "incidencias")
  expect(screen.getAllByRole("article")).toHaveLength(1)
  await decide(user, 367, "Aceptar")
  expect(field(367).getByText("Aceptada")).toBeTruthy()
  expect(field(367).getAllByRole("button", { name: /Abrir evidencia/ })).toHaveLength(2)
  await user.click(field(367).getByRole("button", { name: "Deshacer" }))
  await decide(user, 367, "Rechazar")
  expect(field(367).getByText("Rechazada")).toBeTruthy()
  expect(field(367).queryByText("Propuesta rechazada en revisión.")).toBeNull()
  for (const action of ["Aceptar", "Corregir", "Rechazar"]) {
    expect(field(367).queryByRole("button", { name: action })).toBeNull()
  }
  expect(field(309).getByRole("button", { name: /Seleccionar variable/ }).getAttribute("aria-pressed")).toBe("true")
  await user.click(field(367).getByRole("button", { name: "Deshacer" }))
  expect(field(367).getByText("Por revisar")).toBeTruthy()
})

test("edita fecha y los tres estados de cada opción sin sustituir el valor automático", async () => {
  const user = await start(/Consulta genérica/)
  await user.click(field(367).getByRole("button", { name: "Corregir" }))
  const date = field(367).getByLabelText("Fecha corregida")
  expect(date.getAttribute("type")).toBe("date")
  expect(field(367).queryByRole("textbox", { name: "Fundamento" })).toBeNull()
  await user.click(field(367).getByRole("button", { name: "Guardar decisión" }))
  expect(field(367).getByRole("alert").textContent).toBe("Introduce una fecha de calendario válida.")
  expect(screen.getByText("0 de 3 variables revisadas")).toBeTruthy()
  expect(field(367).queryByRole("button", { name: "Rechazar" })).toBeNull()
  fireEvent.change(date, { target: { value: "2024-06-13" } })
  await user.click(field(367).getByRole("button", { name: "Guardar decisión" }))
  expect(field(367).getByText("Sin propuesta")).toBeTruthy()
  expect(field(367).getByText("13/06/2024").closest("details")).toBeNull()

  expect(field(342).queryByLabelText("Alcance de la decisión")).toBeNull()
  await decide(user, 342, "Aceptar")
  expect(field(342).getByText("Aceptada")).toBeTruthy()

  await user.click(field(342).getByRole("button", { name: "Corregir" }))
  const options = within(field(342).getByRole("group", { name: "Opciones corregidas" }))
  const surgery = within(options.getByRole("group", { name: "Cirugía" }))
  const chemotherapy = within(options.getByRole("group", { name: "Quimioterapia" }))
  const radiotherapy = within(options.getByRole("group", { name: "Radioterapia" }))
  const immunotherapy = within(options.getByRole("group", { name: "Inmunoterapia" }))
  expect(options.getAllByRole("radio")).toHaveLength(12)
  expect((surgery.getByRole("radio", { name: "Sin determinar" }) as HTMLInputElement).checked).toBe(true)
  expect((chemotherapy.getByRole("radio", { name: "Sí" }) as HTMLInputElement).checked).toBe(true)
  await user.click(surgery.getByRole("radio", { name: "No" }))
  await user.click(radiotherapy.getByRole("radio", { name: "Sí" }))
  expect((immunotherapy.getByRole("radio", { name: "Sin determinar" }) as HTMLInputElement).checked).toBe(true)
  await user.click(field(342).getByRole("button", { name: "Guardar decisión" }))
  expect(field(342).getByText("Aceptada")).toBeTruthy()
  expect(field(342).getByText(/Cirugía: No.*Quimioterapia: Sí.*Radioterapia: Sí.*Inmunoterapia: Sin determinar/)).toBeTruthy()
  expect(field(342).getByText("Quimioterapia", { selector: "span" }).closest("details")).toBeTruthy()
  await user.click(field(342).getByRole("button", { name: "Deshacer" }))
  expect(field(342).getByText("Por revisar")).toBeTruthy()
})

test("confirma el campo sin propuesta y permite deshacer el vacío", async () => {
  const user = await start(/Consulta genérica/)
  expect(field(367).queryByRole("button", { name: "Dejar vacío" })).toBeNull()
  expect(field(367).getByRole("button", { name: "Corregir" })).toBeTruthy()
  expect(field(367).getByRole("button", { name: "Rechazar" })).toBeTruthy()
  await decide(user, 367, "Aceptar")
  expect(field(367).getByText("Sin propuesta")).toBeTruthy()
  expect(field(367).getByText("Aceptada")).toBeTruthy()
  expect(field(367).getByText("Excluida")).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  expect(screen.getByText("Aceptados").parentElement?.textContent).toBe("Aceptados1")
  expect(screen.queryByText("Vacíos confirmados")).toBeNull()
  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  await user.click(field(367).getByRole("button", { name: "Deshacer" }))
  expect(field(367).getByText("Por revisar")).toBeTruthy()
})

test("permite aceptar una propuesta ambigua y conserva su estado clínico visible", async () => {
  const service: ExecutionService = {
    ...simulatedService,
    async run(input) {
      const result = await simulatedService.run(input)
      return {
        ...result,
        fields: result.fields.map(item => item.row === 309
          ? { ...item, clinicalState: "ambiguo_o_insuficiente" } : item),
      }
    },
  }
  const user = await start(undefined, service)
  await decide(user, 309, "Aceptar")
  expect(field(309).getByText("Aceptada")).toBeTruthy()
  expect(field(309).getByText("Ambiguo o insuficiente")).toBeTruthy()
  expect(field(309).getByText("Pendiente de incorporación")).toBeTruthy()
})

test("los códigos y estados secundarios quedan bajo detalles desplegables", async () => {
  const user = await start()
  const tumor = field(309)
  const code = tumor.getByText("Código REDCap: 1")
  const details = code.closest<HTMLDetailsElement>("details")
  expect(details?.open).toBe(false)
  expect(tumor.getByText("tipo_tumor1").closest("details")).toBe(details)
  expect(tumor.getByText("Validado").closest("details")).toBe(details)
  await user.click(tumor.getByText("Detalles técnicos"))
  expect(details?.open).toBe(true)
})

test("agrupa propuesta, corrección y vacío en Aceptadas y muestra solo cuatro métricas", async () => {
  const user = await start(/Consulta genérica/)
  await decide(user, 309, "Aceptar")
  await user.click(field(342).getByRole("button", { name: "Corregir" }))
  await user.click(field(342).getByRole("button", { name: "Guardar decisión" }))
  await decide(user, 367, "Aceptar")

  const filter = screen.getByRole("combobox", { name: "Filtrar variables" })
  await user.selectOptions(filter, "accepted")
  expect(screen.getAllByRole("article")).toHaveLength(3)
  await user.selectOptions(filter, "pending")
  expect(screen.queryAllByRole("article")).toHaveLength(0)
  await user.selectOptions(filter, "rejected")
  expect(screen.queryAllByRole("article")).toHaveLength(0)
  await user.selectOptions(filter, "accepted")
  await decide(user, 309, "Rechazar")
  expect(screen.getAllByRole("article")).toHaveLength(2)
  await user.selectOptions(filter, "rejected")
  expect(screen.getAllByRole("article")).toHaveLength(1)
  expect(field(309).getByText("Rechazada")).toBeTruthy()

  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  const metrics = screen.getByText("Campos evaluados").closest("dl")!
  expect([...metrics.querySelectorAll("dt")].map(item => item.textContent))
    .toEqual(["Campos evaluados", "Aceptados", "Rechazados", "Pendientes"])
  expect([...metrics.querySelectorAll("dd")].map(item => item.textContent)).toEqual(["3", "2", "1", "0"])
  expect(screen.getByText("Todavía no hay asignaciones proponibles.")).toBeTruthy()
})

test("revisa el 367 como única variable y mantiene el valor fuera del subconjunto proponible", async () => {
  const user = userEvent.setup()
  render(<App service={simulatedService} />)
  await user.click(screen.getByRole("checkbox", { name: "Seleccionar campos disponibles de Datos Tumorales" }))
  await user.click(screen.getByText("Tratamiento del Tumor", { exact: true }))
  await user.click(screen.getByRole("checkbox", { name: /Tipo de tratamiento · 342/ }))
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar simulación" }))
  await screen.findByRole("heading", { name: "Resultados de extracción" })
  expect(screen.getAllByRole("article")).toHaveLength(1)

  await decide(user, 367, "Aceptar")
  expect(field(367).getByText("Aceptada")).toBeTruthy()
  expect(field(367).getByText("Pendiente de incorporación")).toBeTruthy()
  await decide(user, 367, "Corregir")
  fireEvent.change(field(367).getByLabelText("Fecha corregida"), { target: { value: "2024-06-13" } })
  await user.click(field(367).getByRole("button", { name: "Guardar decisión" }))
  expect(field(367).getByText("13/06/2024").closest("details")).toBeNull()
  expect(field(367).getByText("12/05/2024", { exact: true }).closest("details")).toBeTruthy()
  expect(field(367).getByText("El último seguimiento de la primera línea fue el 12/05/2024.")).toBeTruthy()

  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  expect(screen.getByText("Aceptados").parentElement?.textContent).toBe("Aceptados1")
  expect(screen.getByText("Todavía no hay asignaciones proponibles.")).toBeTruthy()
})
