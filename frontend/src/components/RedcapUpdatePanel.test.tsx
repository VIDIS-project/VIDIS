import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, expect, test, vi } from "vitest"
import { RedcapUpdatePanel } from "./RedcapUpdatePanel"
import type { RedcapOperation, RedcapUpdate } from "../execution/redcap-update"

afterEach(cleanup)

test("confirma los conflictos por separado y tras perder la respuesta solo consulta y reconcilia", async () => {
  const operation: RedcapOperation = {
    id: "operation", version: 1, reviewVersion: 1, context: { record: "SYN-004" },
    state: "pendiente_confirmacion", checking: false, code: null, message: null,
    diff: [{ column: "usos_material___2", kind: "conflicto", previous: "0", proposed: "1" }],
    exclusions: [], observations: [], operation: "actualizacion", destination: "proyecto-ficticio",
    payload: null, recordId: null,
  }
  const service: RedcapUpdate = {
    status: vi.fn(async () => ({
      available: true, reason: null, message: null, version: 1, destination: "proyecto-ficticio",
      contextFields: [{ key: "record" as const, required: true }], operations: [], updateAvailable: true, creation: null,
    })),
    preview: vi.fn(async () => operation),
    confirm: vi.fn(async () => { throw new Error("Respuesta perdida.") }),
    operation: vi.fn(async () => ({ ...operation, state: "resultado_incierto" as const })),
    reconcile: vi.fn(async () => ({ ...operation, state: "verificada" as const })),
  }
  render(<RedcapUpdatePanel service={service} version={1} onRefresh={vi.fn()} />)
  fireEvent.change(await screen.findByLabelText("Registro"), { target: { value: "SYN-004" } })
  fireEvent.click(screen.getByLabelText(/He verificado/))
  fireEvent.click(screen.getByRole("button", { name: "Preparar diferencias" }))
  const table = await screen.findByRole("table", { name: "Diferencias REDCap" })
  expect(within(table).getByText("0")).toBeTruthy()
  expect(within(table).getByText("1")).toBeTruthy()
  fireEvent.click(screen.getByLabelText("Confirmo los cambios mostrados"))
  const confirm = screen.getByRole("button", { name: "Confirmar actualización" })
  expect((confirm as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByLabelText("Autorizo sustituir usos_material___2"))
  fireEvent.click(confirm)
  fireEvent.click(confirm)
  fireEvent.click(await screen.findByRole("button", { name: "Consultar resultado" }))
  expect(service.confirm).toHaveBeenCalledTimes(1)
  await screen.findByRole("button", { name: "Reconciliar por lectura" })
  fireEvent.change(screen.getByLabelText("Registro"), { target: { value: "SYN-002" } })
  fireEvent.click(screen.getByRole("button", { name: "SYN-004 · Resultado incierto · Revisión 1" }))
  fireEvent.click(await screen.findByRole("button", { name: "Reconciliar por lectura" }))
  expect(await screen.findByText("Actualización verificada")).toBeTruthy()
  expect(service.confirm).toHaveBeenCalledTimes(1)
})

test("elige alta con autonumeración, muestra el payload y confirma con una acción propia", async () => {
  const operation: RedcapOperation = {
    id: "create", version: 3, reviewVersion: 1, context: { event: "basal_arm_1" },
    state: "pendiente_confirmacion", checking: false, code: null, message: null,
    operation: "alta", destination: "proyecto-ficticio", recordId: null,
    payload: { demo_identity: "PERSON-A", redcap_event_name: "basal_arm_1", usos_material___6: "0" },
    diff: [], exclusions: [], observations: [],
  }
  const service: RedcapUpdate = {
    status: vi.fn(async () => ({
      available: true, reason: null, message: null, version: 1, destination: "proyecto-ficticio",
      contextFields: [{ key: "record" as const, required: true }], operations: [], updateAvailable: true,
      creation: { idStrategy: "auto" as const, event: "basal_arm_1" },
    })),
    preview: vi.fn(async () => operation),
    confirm: vi.fn(async () => ({ ...operation, state: "verificada" as const, recordId: "1" })),
    operation: vi.fn(async () => operation),
    reconcile: vi.fn(async () => operation),
  }
  render(<RedcapUpdatePanel service={service} version={1} onRefresh={vi.fn()} />)
  fireEvent.change(await screen.findByLabelText("Operación REDCap"), { target: { value: "alta" } })
  expect(screen.queryByLabelText("Registro")).toBeNull()
  fireEvent.change(screen.getByLabelText("Identidad sintética"), { target: { value: "PERSON-A" } })
  fireEvent.click(screen.getByLabelText(/He verificado/))
  fireEvent.click(screen.getByRole("button", { name: "Preparar alta" }))
  const table = await screen.findByRole("table", { name: "Valores del alta REDCap" })
  expect(within(table).getByText("PERSON-A")).toBeTruthy()
  expect(within(table).getByText("0")).toBeTruthy()
  expect(within(table).queryByText("demo_id")).toBeNull()
  expect(service.preview).toHaveBeenCalledWith({
    expectedVersion: 1, identityConfirmed: true, operation: "alta",
    context: { identity: "PERSON-A", event: "basal_arm_1" },
  }, expect.any(AbortSignal))
  const confirm = screen.getByRole("button", { name: "Confirmar alta" })
  expect((confirm as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByLabelText("Confirmo el alta con los valores mostrados"))
  fireEvent.click(confirm)
  fireEvent.click(confirm)
  expect(await screen.findByText("Alta verificada")).toBeTruthy()
  expect(screen.getByText("Identificador definitivo · 1")).toBeTruthy()
  expect(service.confirm).toHaveBeenCalledTimes(1)
})
