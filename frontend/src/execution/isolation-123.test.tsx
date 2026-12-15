import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "../App"
import { ExecutionResults } from "../components/ExecutionResults"
import { createHttpService } from "./http-service"
import { revisionCase } from "./revision-test-fixtures"
import { simulatedService } from "./simulated-service"
import type { PdfDocument } from "../viewer/pdf-engine"

const loadPdf = vi.hoisted(() => vi.fn((_url: string, _authorization?: string, _onUnauthorized?: () => void) =>
  ({ promise: new Promise<PdfDocument>(() => {}), destroy: vi.fn(async () => {}) })))
vi.mock("../viewer/pdf-engine", () => ({ loadPdf, inspectPdfPages: async () => 1 }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  loadPdf.mockClear()
})

const fieldId = "fecha_ultimo_seguimiento_l"
const origin = { resultId: "C1", mentionId: "M1" }

function reviewPayload(runId: string, version: number, confirmed: boolean) {
  const fixture = structuredClone(revisionCase("initial").response)
  return {
    ...fixture,
    schemaVersion: "1.3",
    version,
    executionId: runId,
    fields: [{ ...fixture.fields[2], fieldId, state: confirmed ? "accepted" : "pending" }],
    decisions: confirmed ? [{
      fieldId, kind: "confirm_suggestion", originalValue: null,
      value: { kind: "date_dmy", value: "12/05/2024" }, displayValue: "12/05/2024",
      suggestionOrigins: [origin], originalOrigins: [], source: "humana",
      actor: "sintetico", decidedAt: "2026-12-09T12:00:00Z", version,
    }] : [],
    reviewedSet: {
      ...fixture.reviewedSet,
      schemaVersion: "1.3",
      executionId: runId,
      reviewVersion: version,
      base: { ...fixture.reviewedSet.base, preparationVersion: "1.3" },
    },
  }
}

function pdfDouble(label: string) {
  const cancel = vi.fn()
  const destroy = vi.fn(async () => {})
  const renderPage = vi.fn<PdfDocument["renderPage"]>((_page, _zoom, container) => {
    const layer = container.ownerDocument.createElement("div")
    layer.textContent = label
    container.append(layer)
    return { promise: Promise.resolve(layer), cancel }
  })
  return { doc: { pageCount: 1, pageWidth: async () => 500, renderPage }, cancel, destroy, renderPage }
}

test.each([
  { name: "pérdida antes de llegar al servidor (sigue viva)", afterClose: "alive" as const },
  { name: "pérdida tras 204 en servidor (404 al resincronizar)", afterClose: "deleted-404" as const },
  { name: "pérdida con sesión caducada (401 al resincronizar)", afterClose: "expired-401" as const },
  { name: "reintento de cierre tras 204 perdido (404 en segundo DELETE)", afterClose: "retry-delete-404" as const },
])("cierre incierto desde resultados desmonta original, decisiones y resumen ($name)", async ({ afterClose }) => {
  const canaryA = "CANARIO-CIERRE-INCIERTO-A"
  const runUrl = "/api/executions/run-a"
  const textUrl = runUrl + "/text-blocks/T1"
  let reviewVersion = 0
  let deleteCalls = 0
  let reviewReads = 0

  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    if (path === "/api/session" && method === "POST") {
      return Response.json({ token: "tok-a", expiresIn: 1800 }, { status: 201 })
    }
    if (path.startsWith("/api/presentation?version=1.1")) {
      return Response.json({
        schemaVersion: "1.1", incorporationEnabled: false, fieldIds: [fieldId], uploadFieldIds: [fieldId],
        examples: [], text: { maxCodePoints: 8000, inferenceMaxCodePoints: 8000 },
      })
    }
    if (path === "/api/executions/text" && method === "POST") {
      return Response.json({ id: "run-a", state: "completada_con_incidencias" }, { status: 202 })
    }
    if (path === runUrl + "/result") {
      return Response.json({
        modality: "texto_pegado", schemaVersion: "1.3",
        textBlocks: [{ blockId: "T1", order: 1, textUrl }],
        issues: [],
        fields: [{
          id: fieldId, row: 367, label: "Fecha del seguimiento",
          value: null, displayValue: null,
          clinicalState: "ambiguo_o_insuficiente", preparationState: "pendiente", incorporationState: "pendiente",
          evidence: [], editor: { kind: "date_dmy" },
          suggestions: [{
            ...origin, value: "12/05/2024", displayValue: "12/05/2024",
            evidence: [], reviewRequired: true, sourceBlocks: [{ kind: "texto", bloque_id: "T1" }],
          }],
        }],
      })
    }
    if (path === textUrl) {
      return Response.json({ schemaVersion: "1.1", blockId: "T1", order: 1, text: `Nota ${canaryA}` })
    }
    if (path === runUrl + "/review/commands" && method === "POST") {
      reviewVersion = 1
      return Response.json({ changed: true, invalidatedFieldIds: [], review: reviewPayload("run-a", 1, true) })
    }
    if (path === runUrl + "/review" && method === "GET") {
      reviewReads += 1
      if (reviewReads === 1) return Response.json(reviewPayload("run-a", 0, false))
      if (afterClose === "deleted-404") {
        return Response.json({ detail: { code: "not_found", message: "No disponible" } }, { status: 404 })
      }
      if (afterClose === "expired-401") {
        return Response.json({ detail: { code: "session_expired", message: "Caducada" } }, { status: 401 })
      }
      return Response.json(reviewPayload("run-a", reviewVersion, true))
    }
    if (path === runUrl && method === "DELETE") {
      deleteCalls += 1
      if (deleteCalls === 1) throw new Error("Respuesta de cierre perdida")
      if (afterClose === "retry-delete-404") {
        return Response.json({ detail: { code: "not_found", message: "Ya eliminada" } }, { status: 404 })
      }
      return new Response(null, { status: 204 })
    }
    throw new Error(`Petición inesperada ${method} ${path}`)
  })

  vi.stubGlobal("fetch", fetcher)
  render(<App service={createHttpService()} />)
  const user = userEvent.setup()

  await user.click(await screen.findByRole("button", { name: "Pegar texto" }))
  fireEvent.change(screen.getByRole("textbox", { name: "Texto pegado" }), { target: { value: `Nota ${canaryA}` } })
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))

  const original = await screen.findByRole("region", { name: "Texto original" })
  await within(original).findByText(`Nota ${canaryA}`)
  await user.click(screen.getByRole("button", { name: "Confirmar sugerencia 1" }))
  await screen.findByText("Sugerencia confirmada")

  // Intentar cerrar desde resultados: el DELETE falla de forma incierta.
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
  expect((await screen.findByRole("alert")).textContent).toContain("No se pudo confirmar el cierre")

  // Durante la incertidumbre: original, decisiones y resumen clínico deben estar desmontados del DOM.
  expect(screen.queryByRole("region", { name: "Texto original" })).toBeNull()
  expect(screen.queryByRole("region", { name: "Variables extraídas" })).toBeNull()
  expect(screen.queryByRole("region", { name: "Conjunto revisado" })).toBeNull()
  expect(screen.queryByText(`Nota ${canaryA}`)).toBeNull()
  expect(screen.queryByText("Sugerencia confirmada")).toBeNull()
  // Acciones de recuperación disponibles.
  expect(screen.getByRole("button", { name: "Actualizar revisión" })).toBeTruthy()
  expect(screen.getByRole("button", { name: "Cerrar ejecución" })).toBeTruthy()

  if (afterClose === "retry-delete-404") {
    await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
    await screen.findByRole("heading", { name: "Nueva extracción" })
    expect(deleteCalls).toBe(2)
    return
  }

  await user.click(screen.getByRole("button", { name: "Actualizar revisión" }))
  if (afterClose === "alive") {
    // El servidor sigue teniendo A: reconstruye la revisión vigente y remonta la vista.
    await screen.findByText("Sugerencia confirmada")
    const restored = await screen.findByRole("region", { name: "Texto original" })
    await within(restored).findByText(`Nota ${canaryA}`)
    expect(screen.queryByRole("alert")).toBeNull()
    await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
    await screen.findByRole("heading", { name: "Nueva extracción" })
    expect(deleteCalls).toBe(2)
  } else {
    // 404 o 401 -> volver al formulario sin restos clínicos.
    await screen.findByRole("heading", { name: "Nueva extracción" })
    expect(screen.queryByText(`Nota ${canaryA}`)).toBeNull()
    expect(screen.queryByRole("region", { name: "Texto original" })).toBeNull()
  }
})

test("respuestas tardías de texto y PDF de A no contaminan el DOM de B ni en cambio D1 -> T1 -> D1", async () => {
  // 1) Lectura textual de A retenida hasta que B (que reutiliza T1) ya está visible.
  let resolveTextA!: (response: Response) => void
  const textAPromise = new Promise<Response>(resolve => { resolveTextA = resolve })
  let runCount = 0

  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    if (path === "/api/session" && method === "POST") {
      return Response.json({ token: "tok-ab", expiresIn: 1800 }, { status: 201 })
    }
    if (path.startsWith("/api/presentation?version=1.1")) {
      return Response.json({
        schemaVersion: "1.1", incorporationEnabled: false, fieldIds: [fieldId], uploadFieldIds: [fieldId],
        examples: [], text: { maxCodePoints: 8000, inferenceMaxCodePoints: 8000 },
      })
    }
    if (path === "/api/executions/text" && method === "POST") {
      const id = ++runCount === 1 ? "run-a" : "run-b"
      return Response.json({ id, state: "completada" }, { status: 202 })
    }
    if (path === "/api/executions/run-a/result") {
      return Response.json({
        modality: "texto_pegado", schemaVersion: "1.1",
        textBlocks: [{ blockId: "T1", order: 1, textUrl: "/api/executions/run-a/text-blocks/T1" }],
        issues: [], fields: [{
          id: fieldId, row: 367, label: "Fecha del seguimiento", value: "10/01/2024", displayValue: "10/01/2024",
          clinicalState: "respaldado", preparationState: "validado", incorporationState: "pendiente",
          evidence: [{ bloque_id: "T1", inicio: 0, fin: 9, fragmento: "CANARIO-A" }], editor: { kind: "date_dmy" },
        }],
      })
    }
    if (path === "/api/executions/run-b/result") {
      return Response.json({
        modality: "texto_pegado", schemaVersion: "1.1",
        textBlocks: [{ blockId: "T1", order: 1, textUrl: "/api/executions/run-b/text-blocks/T1" }],
        issues: [], fields: [{
          id: fieldId, row: 367, label: "Fecha del seguimiento", value: "20/02/2025", displayValue: "20/02/2025",
          clinicalState: "respaldado", preparationState: "validado", incorporationState: "pendiente",
          evidence: [{ bloque_id: "T1", inicio: 0, fin: 9, fragmento: "CANARIO-B" }], editor: { kind: "date_dmy" },
        }],
      })
    }
    if (path === "/api/executions/run-a/text-blocks/T1") return textAPromise
    if (path === "/api/executions/run-b/text-blocks/T1") {
      return Response.json({ schemaVersion: "1.1", blockId: "T1", order: 1, text: "CANARIO-B texto limpio" })
    }
    if (path.endsWith("/review") && method === "GET") {
      const id = path.includes("run-a") ? "run-a" : "run-b"
      const fixture = structuredClone(revisionCase("initial").response)
      return Response.json({
        ...fixture, schemaVersion: "1.1", version: 0, executionId: id,
        fields: [{ ...fixture.fields[2], fieldId, state: "pending" }],
        reviewedSet: { ...fixture.reviewedSet, schemaVersion: "1.1", executionId: id, reviewVersion: 0,
          base: { ...fixture.reviewedSet.base, preparationVersion: "1.1" } },
      })
    }
    if (path === "/api/executions/run-a" && method === "DELETE") return new Response(null, { status: 204 })
    if (path === "/api/executions/run-b" && method === "DELETE") return new Response(null, { status: 204 })
    throw new Error(`Petición inesperada ${method} ${path}`)
  })

  vi.stubGlobal("fetch", fetcher)
  render(<App service={createHttpService()} />)
  const user = userEvent.setup()

  // Abrir A: su lectura de T1 queda retenida en "Cargando texto…".
  await user.click(await screen.findByRole("button", { name: "Pegar texto" }))
  fireEvent.change(screen.getByRole("textbox", { name: "Texto pegado" }), { target: { value: "CANARIO-A" } })
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))
  await screen.findByText("Cargando texto…")

  // Cerrar A antes de que llegue T1 de A y abrir B reutilizando T1.
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await screen.findByRole("heading", { name: "Nueva extracción" })
  await user.click(screen.getByRole("button", { name: "Pegar texto" }))
  fireEvent.change(screen.getByRole("textbox", { name: "Texto pegado" }), { target: { value: "CANARIO-B texto limpio" } })
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))

  const viewerB = await screen.findByRole("region", { name: "Texto original" })
  await within(viewerB).findByText("CANARIO-B")
  expect(viewerB.querySelector("pre")?.textContent).toBe("CANARIO-B texto limpio")

  // Entregar la respuesta tardía de A cuando B ya está en pantalla.
  await act(async () => {
    resolveTextA(Response.json({ schemaVersion: "1.1", blockId: "T1", order: 1, text: "CANARIO-A TARDIO" }))
    await Promise.resolve()
  })
  expect(viewerB.querySelector("pre")?.textContent).toBe("CANARIO-B texto limpio")
  expect(screen.queryByText(/CANARIO-A/)).toBeNull()

  // 2) Secuencia PDF -> texto -> el mismo PDF (A -> B -> A): primera carga PDF retenida no pisa la segunda.
  cleanup()
  let resolveFirstPdf!: (doc: PdfDocument) => void
  const firstPdf = pdfDouble("CANARIO-PDF-PRIMERO-TARDIO")
  const secondPdf = pdfDouble("CANARIO-PDF-SEGUNDO-VIGENTE")
  loadPdf
    .mockReturnValueOnce({ promise: new Promise<PdfDocument>(r => { resolveFirstPdf = r }), destroy: firstPdf.destroy })
    .mockReturnValueOnce({ promise: Promise.resolve(secondPdf.doc), destroy: secondPdf.destroy })

  render(<ExecutionResults describeField={simulatedService.describeField} result={{
    documents: [{ id: "D1", filename: "mismo.pdf", pdfUrl: "/api/executions/col/documents/D1" }],
    sources: [
      { id: "D1", kind: "pdf", label: "mismo.pdf", available: true },
      { id: "T1", kind: "texto", label: "Nota 1", available: true, textBlock: { id: "T1", read: async () => "Nota T1" } },
    ],
    fields: [{
      id: fieldId, row: 367, label: "Fecha del seguimiento", value: null, displayValue: null,
      clinicalState: "ambiguo_o_insuficiente", preparationState: "pendiente", incorporationState: "pendiente",
      reviewState: "pendiente", reason: null, evidence: [],
    }],
  }} />)

  const selector = screen.getByRole("combobox", { name: "Fuente documental" })
  expect(screen.getByText("Cargando PDF…")).toBeTruthy()
  await user.selectOptions(selector, "T1")
  expect(firstPdf.destroy).toHaveBeenCalledOnce()
  await screen.findByText("Nota T1")
  await user.selectOptions(selector, "D1")
  await screen.findByText("CANARIO-PDF-SEGUNDO-VIGENTE")

  // Resolver la primera carga retenida del mismo PDF D1 tras volver a D1.
  await act(async () => {
    resolveFirstPdf(firstPdf.doc)
    await Promise.resolve()
  })
  await waitFor(() => expect(screen.getByText("CANARIO-PDF-SEGUNDO-VIGENTE")).toBeTruthy())
  expect(screen.queryByText("CANARIO-PDF-PRIMERO-TARDIO")).toBeNull()
  expect(firstPdf.renderPage).not.toHaveBeenCalled()
})

test("muestra la omisión de contexto junto a los originales de la colección", async () => {
  render(<ExecutionResults describeField={simulatedService.describeField} result={{
    documents: [],
    sources: [
      { id: "D1", kind: "pdf", label: "ilegible.pdf", available: false },
      { id: "T1", kind: "texto", label: "Nota 1", available: true, textBlock: { id: "T1", read: async () => "Original de la nota" } },
    ],
    issues: [
      { code: "collection_context_omitted", message: "T1: se omitieron 1 de 1 bloques por el presupuesto de contexto." },
      { code: "limited_reading", message: "Lectura del PDF limitada.", documentId: "D1" },
    ],
    fields: [],
  }} />)
  const incidencias = screen.getByRole("list", { name: "Límites de las fuentes" })
  expect(within(incidencias).getByText(/T1: se omitieron/)).toBeTruthy()
  expect(within(incidencias).getByText(/D1.*Lectura del PDF limitada/)).toBeTruthy()
  expect(await screen.findByText("Original de la nota")).toBeTruthy()
})
