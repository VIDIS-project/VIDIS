import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "../App"
import { createHttpService } from "./http-service"
import type { ResultField } from "./service"
import { revisionCase } from "./revision-test-fixtures"
import { pilotFieldIds } from "../variables/catalog"

const loadPdf = vi.hoisted(() => vi.fn((_url: string, _authorization?: string, _onUnauthorized?: () => void) =>
  ({ promise: new Promise(() => {}), destroy: async () => {} })))
vi.mock("../viewer/pdf-engine", () => ({ loadPdf, inspectPdfPages: async () => 1 }))
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  loadPdf.mockClear()
})

const runUrl = "/api/executions/abc"
const pdfUrl = runUrl + "/documents/D1"
const quote = "Última consulta el 12/05/2024."
const pollResult = { timeout: 5000 }

function fakeApi(failure?: "offline" | "pipeline" | "close" | "lost-start" | "restarted-after-connect",
  preparationState: ResultField["preparationState"] = "sin_dato", withSuggestion: boolean | "unverified" = false) {
  const suggestionEvidence = {
    documento_id: "D1", archivo: "onco_digital_consulta.pdf", pagina: 1, bloque_id: "B3",
    fragmento: "Último seguimiento de la primera línea el 12/05/2024.",
    supports: ["mencion", "fecha_hecho"], documentDate: null,
  }
  let polls = 0
  let closes = 0
  let sessions = 0
  let reviewVersion = 0
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    const headers = new Headers(init?.headers)
    expect(init?.mode).toBe("cors")
    expect(init?.credentials).toBe("omit")
    expect(init?.redirect).toBe("error")
    expect(init?.referrerPolicy).toBe("no-referrer")
    expect(init?.cache).toBe("no-store")
    if (failure === "offline") throw new Error("ECONNREFUSED")
    if (url === "/api/session" && method === "POST") {
      expect(headers.get("X-CU04-Session")).toBe("new")
      sessions++
      return Response.json({ token: sessions === 1 ? "secret" : "new-secret", expiresIn: 1800 }, { status: 201 })
    }
    expect(headers.get("Authorization")).toBe(sessions === 1 ? "Bearer secret" : "Bearer new-secret")
    if (url === "/api/presentation?version=1.1") return Response.json({
      version: 1, examples: [{ id: "consulta", title: "Consulta genérica", filename: "onco_digital_consulta.pdf" }],
      fieldIds: pilotFieldIds, incorporationEnabled: false,
    })
    if (url === "/api/executions" && method === "POST") {
      expect(JSON.parse(String(init?.body))).toEqual({ exampleId: "consulta", singlePatient: true, fieldIds: [pilotFieldIds[2]] })
      if (failure === "restarted-after-connect" && sessions === 1) return Response.json({
        detail: { message: "La sesión no está disponible o ha caducado." },
      }, { status: 401 })
      if (failure === "lost-start") throw new Error("Conexión perdida después de enviar")
      return Response.json({ id: "abc", state: "recibida", stage: null }, { status: 202, headers: { Location: runUrl } })
    }
    if (url === "/api/session" && method === "DELETE") return new Response(null, { status: 204 })
    if (url === runUrl && method === "DELETE") {
      if (failure === "close" && closes++ === 0) return Response.json({}, { status: 500 })
      return new Response(null, { status: 204 })
    }
    if (url === runUrl) {
      if (failure === "pipeline") return Response.json({
        id: "abc", state: "fallida", stage: "clinica",
        issue: { code: "fallo_clinico", diagnosticCode: "ejecucion_clinica_fallida", message: "No se pudo completar el recorrido digital.",
          stage: "clinica", diagnosticId: "diag-sintetico" },
      })
      return Response.json({ id: "abc", state: polls++ ? "completada_con_incidencias" : "en_curso", stage: "clinica" })
    }
    if (url === runUrl + "/review" || url === runUrl + "/review/commands") {
      const fieldId = pilotFieldIds[2]
      const initial = revisionCase("initial").response
      const changed = method === "POST"
      const version = reviewVersion = changed ? 1 : reviewVersion
      const origin = { resultId: "C1", mentionId: "M1" }
      const kind = withSuggestion ? "confirm_suggestion" : "leave_empty"
      if (changed) expect(JSON.parse(String(init?.body))).toEqual({
        kind, fieldId, expectedVersion: 0, ...(withSuggestion ? { suggestionOrigin: origin } : {}),
      })
      const review = {
        ...initial, version, executionId: "abc",
        fields: [{ ...initial.fields[2], fieldId, state: changed ? withSuggestion ? "accepted" : "empty" : "pending" }],
        decisions: changed ? [{ fieldId, kind, originalValue: null,
          value: withSuggestion ? {kind: "date_dmy", value: "12/05/2024"} : null,
          displayValue: withSuggestion ? "12/05/2024" : null,
          ...(withSuggestion ? { suggestionOrigins: [origin] } : {}),
          originalOrigins: [], source: "humana", actor: "sintetico", decidedAt: "2026-12-04T20:00:00Z", version }] : [],
        reviewedSet: { ...initial.reviewedSet, executionId: "abc", reviewVersion: version },
      }
      return Response.json(changed ? { review, changed, invalidatedFieldIds: [] } : review)
    }
    if (url === runUrl + "/csv") return Response.json({
      available: false, reason: "empty_reviewed_set", message: "La revisión vigente no contiene asignaciones proponibles aprobadas.",
      version: reviewVersion, format: null, destination: null, operations: [], contextFields: [],
    })
    if (url === runUrl + "/result") return Response.json({
      documents: [{ id: "D1", filename: "onco_digital_consulta.pdf", pdfUrl }],
      issues: [{
        code: "evidencia_mencion_ausente", message: "Falta evidencia que sustente la mención.",
        stage: "clinica", variableOrdinal: 1, diagnosticId: "diag-parcial-sintetico",
      }],
      fields: [{
        id: pilotFieldIds[2], row: 367, label: "Fecha último seguimiento línea 1", value: null, displayValue: null,
        clinicalState: "ambiguo_o_insuficiente", preparationState, incorporationState: "pendiente",
        evidence: [{ documento_id: "D1", archivo: "onco_digital_consulta.pdf", pagina: 1, bloque_id: "B3", fragmento: quote }],
        editor: { kind: "date_dmy" },
        suggestions: withSuggestion ? [{
          resultId: "C1",
          mentionId: "M1",
          value: "12/05/2024",
          displayValue: "12/05/2024",
          optionState: null,
          evidence: withSuggestion === "unverified" ? [] : [suggestionEvidence, suggestionEvidence],
          ...(withSuggestion === "unverified" ? {
            reviewRequired: true,
            sourceBlocks: [{ documento_id: "D1", archivo: "onco_digital_consulta.pdf", pagina: 1,
              bloque_id: "B3", fragmento: "Texto original del bloque para comprobar." }],
          } : {}),
        }] : [],
      }],
    })
    throw new Error(`Petición inesperada ${method} ${url}`)
  })
  vi.stubGlobal("fetch", fetcher)
  return fetcher
}

async function start() {
  const user = userEvent.setup()
  const chooseExample = screen.queryByRole("button", { name: "Cargar mis PDF" }) ? null :
    await screen.findByRole("button", { name: "Usar un ejemplo" })
  if (chooseExample) {
    await user.click(chooseExample)
    await screen.findByRole("radio", { name: /Consulta genérica/ })
    await user.click(screen.getByRole("checkbox", { name: "Seleccionar todos los campos disponibles" }))
    await user.click(screen.getByText("Tratamiento del Tumor", { exact: true }))
    await user.click(screen.getByRole("checkbox", { name: /367/ }))
  }
  const patient = screen.getByRole("checkbox", { name: /único paciente/ })
  if (!patient.matches(":checked")) await user.click(patient)
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))
  return user
}

test("consulta el estado real y presenta solo los resultados solicitados con documento autorizado", async () => {
  const fetcher = fakeApi()
  render(<App service={createHttpService()} />)
  const user = await start()
  await screen.findByText("Interpretando el contenido clínico…")
  await screen.findByText(quote, undefined, pollResult)
  expect(screen.getAllByRole("article")).toHaveLength(1)
  expect(screen.queryByText("Detalles técnicos de la ejecución")).toBeNull()
  const diagnostics = within(screen.getByRole("article")).getByText("Detalles técnicos")
  await user.click(diagnostics)
  expect(within(diagnostics.parentElement!).getByText(pilotFieldIds[2])).toBeTruthy()
  await waitFor(() => expect(loadPdf).toHaveBeenCalledWith(pdfUrl, "Bearer secret", expect.any(Function)))
  expect(screen.getByRole("button", { name: "Ajustes" })).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Confirmar vacío" }))
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  const csv = within(screen.getByRole("region", { name: "Exportación CSV" }))
  expect((await csv.findByText("La revisión vigente no contiene asignaciones proponibles aprobadas.")).getAttribute("role")).toBe("status")
  expect(csv.queryByRole("button", { name: "Preparar vista previa" })).toBeNull()
  expect(screen.queryByText(/reglas ficticias/)).toBeNull()
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  const dialog = screen.getByRole("alertdialog")
  await user.click(within(dialog).getByRole("button", { name: "Descartar y cerrar" }))
  await screen.findByRole("heading", { name: "Nueva extracción" })
  expect(fetcher.mock.calls.some(([url, opts]) => url === runUrl && opts?.method === "DELETE")).toBe(true)
})

test("informa del backend inaccesible sin cargar la demo", async () => {
  const fetcher = fakeApi("offline")
  render(<App service={createHttpService()} />)
  expect((await screen.findByRole("alert")).textContent).toContain("No se pudo contactar con el servidor local")
  expect(screen.queryByRole("radio")).toBeNull()
  expect(screen.queryByRole("button", { name: "Iniciar simulación" })).toBeNull()
  expect(fetcher).toHaveBeenCalledTimes(1)
})

test("muestra la preparación pendiente del piloto sin presentarla como sin dato", async () => {
  fakeApi(undefined, "pendiente")
  render(<App service={createHttpService()} />)
  const user = await start()
  await screen.findByText(quote, undefined, pollResult)
  await user.click(screen.getByText("Detalles técnicos"))
  expect(screen.getByText("Pendiente de resolución o revisión")).toBeTruthy()
  expect(screen.queryByText("Sin dato para preparar")).toBeNull()
})

test("un fallo del pipeline conserva su mensaje y elimina la ejecución sin presentar resultados", async () => {
  const fetcher = fakeApi("pipeline")
  render(<App service={createHttpService()} />)
  await start()
  expect((await screen.findByRole("alert")).textContent)
    .toContain("Fase clínica. No se pudo completar el recorrido digital. Diagnóstico diag-sintetico.")
  expect(screen.queryByRole("heading", { name: "Resultados de extracción" })).toBeNull()
  expect(fetcher.mock.calls.some(([url, opts]) => url === runUrl && opts?.method === "DELETE")).toBe(true)
})

test("permite reintentar un cierre que todavía no ha confirmado el servidor sin exponer el resultado", async () => {
  fakeApi("close")
  render(<App service={createHttpService()} />)
  const user = await start()
  await screen.findByText(quote, undefined, pollResult)
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  expect((await screen.findByRole("alert")).textContent).toContain("No se pudo confirmar el cierre")
  expect(screen.queryByText(quote)).toBeNull()
  expect(screen.queryByRole("region", { name: "Visor PDF" })).toBeNull()
  expect(screen.queryByRole("region", { name: "Variables extraídas" })).toBeNull()
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await screen.findByRole("heading", { name: "Nueva extracción" })
})

test("revoca la sesión cuando se pierde la respuesta de creación", async () => {
  const fetcher = fakeApi("lost-start")
  render(<App service={createHttpService()} />)
  await start()
  expect((await screen.findByRole("alert")).textContent).toContain("No se pudo contactar con el servidor local")
  expect(fetcher.mock.calls.some(([url, opts]) => url === "/api/session" && opts?.method === "DELETE")).toBe(true)
})

test("descarta la revisión y el documento visible cuando vence la sesión", async () => {
  fakeApi()
  render(<App service={createHttpService()} />)
  const user = await start()
  await screen.findByText(quote, undefined, pollResult)
  await user.click(screen.getByRole("button", { name: "Confirmar vacío" }))
  vi.spyOn(Date, "now").mockReturnValue(Date.now() + 31 * 60 * 1000)
  fireEvent(document, new Event("visibilitychange"))
  expect((await screen.findByRole("alert")).textContent).toContain("La sesión ha caducado")
  expect(screen.queryByText(quote)).toBeNull()
  expect(screen.queryByRole("region", { name: "Visor PDF" })).toBeNull()
})

test("una reconexión después de reiniciar el backend descarta el token rechazado", async () => {
  let opened = 0
  const tokens: (string | null)[] = []
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/session" && init?.method === "POST") {
      return Response.json({ token: `session-${++opened}`, expiresIn: 1800 }, { status: 201 })
    }
    expect(url).toBe("/api/presentation?version=1.1")
    const bearer = new Headers(init?.headers).get("Authorization")
    tokens.push(bearer)
    if (tokens.length === 1) throw new Error("Backend reiniciándose")
    if (bearer === "Bearer session-1") return Response.json({
      detail: { message: "La sesión no está disponible o ha caducado." },
    }, { status: 401 })
    return Response.json({
      version: 1, examples: [{ id: "consulta", title: "Consulta genérica", filename: "onco_digital_consulta.pdf" }],
      fieldIds: pilotFieldIds, incorporationEnabled: false,
    })
  }))
  const user = userEvent.setup()
  render(<App service={createHttpService()} />)
  await user.click(await screen.findByRole("button", { name: "Reintentar conexión" }))
  await screen.findByRole("button", { name: "Usar un ejemplo" })
  expect(tokens).toEqual(["Bearer session-1", "Bearer session-1", "Bearer session-2"])
  expect(opened).toBe(2)
})

test("un 401 al crear la ejecución exige una nueva solicitud y usa el token renovado", async () => {
  const fetcher = fakeApi("restarted-after-connect")
  render(<App service={createHttpService()} />)
  await start()
  expect((await screen.findByRole("alert")).textContent).toContain("La sesión no está disponible o ha caducado")
  const creationTokens = () => fetcher.mock.calls
    .filter(([url, opts]) => url === "/api/executions" && opts?.method === "POST")
    .map(([, opts]) => new Headers(opts?.headers).get("Authorization"))
  expect(creationTokens()).toEqual(["Bearer secret"])
  await start()
  await screen.findByText(quote, undefined, pollResult)
  expect(creationTokens()).toEqual(["Bearer secret", "Bearer new-secret"])
})

test("un 401 del visor descarta el resultado y el siguiente intento abre otra sesión", async () => {
  fakeApi()
  render(<App service={createHttpService()} />)
  await start()
  await screen.findByText(quote, undefined, pollResult)
  act(() => loadPdf.mock.lastCall?.[2]?.())
  expect((await screen.findByRole("alert")).textContent).toContain("La sesión ya no está disponible")
  expect(screen.queryByText(quote)).toBeNull()
  await start()
  await screen.findByText(quote, undefined, pollResult)
  expect(loadPdf).toHaveBeenLastCalledWith(pdfUrl, "Bearer new-secret", expect.any(Function))
})

test("prioriza PDF propios, permite quitar archivos y envía una carga multipart declarada", async () => {
  const submitted = vi.fn()
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url === "/api/session") return Response.json({ token: "secret", expiresIn: 1800 })
    if (url === "/api/presentation?version=1.1") return Response.json({
      version: 1, examples: [], fieldIds: pilotFieldIds, incorporationEnabled: false,
    })
    if (url === "/api/executions/uploads") {
      const body = init?.body as FormData
      submitted(body)
      return Response.json({ detail: { message: "Selecciona un modelo Ollama local." } }, { status: 422 })
    }
    throw new Error("Petición inesperada")
  })
  render(<App service={createHttpService()} />)
  const user = userEvent.setup()
  const picker = await screen.findByLabelText("Seleccionar PDF")
  const first = new File(["%PDF-1.7"], "primero.pdf", { type: "application/pdf" })
  const second = new File(["%PDF-1.7"], "segundo.pdf", { type: "application/pdf" })
  const invalid = new File(["texto"], "formato.txt", { type: "text/plain" })
  await user.upload(picker, first)
  fireEvent.drop(screen.getByTestId("pdf-drop"), { dataTransfer: { files: [second, invalid], types: ["Files"] } })
  expect(await screen.findByText("segundo.pdf")).toBeTruthy()
  expect((await screen.findByRole("alert")).textContent).toContain("formato.txt")
  await user.click(screen.getByRole("button", { name: /Quitar primero.pdf/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))
  expect(submitted).not.toHaveBeenCalled()
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))
  expect(await screen.findByText("Selecciona un modelo Ollama local.")).toBeTruthy()
  const body: FormData = submitted.mock.calls[0][0]
  expect((body.getAll("files") as File[]).map(file => file.name)).toEqual(["segundo.pdf"])
  expect(JSON.parse(String(body.get("selection")))).toEqual({ singlePatient: true, fieldIds: pilotFieldIds })
})

test("distingue el bloque original de una sugerencia con respaldo sin verificar", async () => {
  fakeApi(undefined, "sin_dato", "unverified")
  render(<App service={createHttpService()} />)
  await start()
  const suggestions = within(await screen.findByRole("region", { name: "Sugerencias para revisión" }, pollResult))
  expect(suggestions.getByText("Respaldo sin verificar. Comprueba el texto original antes de confirmar.")).toBeTruthy()
  expect(suggestions.getByRole("button", { name: /Abrir PDF · pág. 1/ })).toBeTruthy()
  expect(suggestions.queryByRole("button", { name: /Abrir evidencia de sugerencia/ })).toBeNull()
  await userEvent.click(suggestions.getByRole("button", { name: "Confirmar sugerencia 1" }))
  expect(await suggestions.findByText("Sugerencia confirmada")).toBeTruthy()
})

test("muestra sugerencias separadas del valor automático", async () => {
  fakeApi(undefined, "pendiente", true)

  render(<App service={createHttpService()} />)
  await start()

  const suggestions = within(
    await screen.findByRole("region", {
      name: "Sugerencias para revisión",
    }, pollResult)
  )

  expect(suggestions.getByText("12/05/2024")).toBeTruthy()

  expect(suggestions.getAllByText(
    "Último seguimiento de la primera línea el 12/05/2024."
  ).length).toBeGreaterThan(0)

  expect(screen.queryByText("Sin propuesta automática")).toBeNull()
  expect(screen.queryByRole("button", { name: "Aceptar" })).toBeNull()
  await userEvent.click(suggestions.getByRole("button", { name: "Confirmar sugerencia 1" }))
  expect(await suggestions.findByText("Sugerencia confirmada")).toBeTruthy()
})

test("rechaza un destino de API ajeno antes de enviar peticiones", async () => {
  const request = vi.fn(async () => Response.json({ token: "sintetico", expiresIn: 1800 }))
  vi.stubGlobal("fetch", request)
  const base = document.createElement("base")
  base.href = "https://destino-no-autorizado.invalid/"
  document.head.prepend(base)
  try {
    await expect(createHttpService().connect!()).rejects.toThrow("No se pudo contactar con el servidor local")
    expect(request).not.toHaveBeenCalled()
  } finally {
    base.remove()
  }
})
