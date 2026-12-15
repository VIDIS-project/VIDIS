import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "../App"
import { createHttpService } from "./http-service"
import { revisionCase } from "./revision-test-fixtures"
import { pilotFieldIds } from "../variables/catalog"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test.each([false, true])("abre y revisa texto por teclado (asistida: %s)", async asistida => {
  const versionResultado = asistida ? "1.3" : "1.1"
  const origin = { resultId: "C1", mentionId: "M1" }
  const block = "😀\nCafé: valor 7\t"
  const fieldId = "fecha_ultimo_seguimiento_l"
  const run = "/api/executions/abc"
  const textUrl = run + "/text-blocks/T1"
  const api = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === "/api/session") return Response.json({ token: "sintetico", expiresIn: 1800 })
    if (path.startsWith("/api/presentation?version=1.1")) return Response.json({
      schemaVersion: "1.1", incorporationEnabled: false, fieldIds: [fieldId], uploadFieldIds: [fieldId], examples: [],
      text: { maxCodePoints: 18, inferenceMaxCodePoints: 16 },
    })
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer sintetico")
    if (path === "/api/executions/text") {
      expect(JSON.parse(String(init?.body))).toEqual({
        schemaVersion: "1.1", fieldIds: [fieldId], singlePatient: true, text: block,
      })
      return Response.json({ id: "abc", state: "completada" }, { status: 202 })
    }
    if (path === run + "/result") return Response.json({
      modality: "texto_pegado", schemaVersion: versionResultado, textBlocks: [{ blockId: "T1", order: 1, textUrl }],
      issues: [], fields: [{
        ...(asistida ? { suggestions: [{ ...origin, value: "12/05/2024", displayValue: "12/05/2024",
          evidence: [], reviewRequired: true, sourceBlocks: [{ kind: "texto", bloque_id: "T1" }],
        }] } : {}),
        id: fieldId, row: 367, label: "Fecha del seguimiento", value: asistida ? null : "12/05/2024", displayValue: asistida ? null : "12/05/2024",
        clinicalState: asistida ? "ambiguo_o_insuficiente" : "respaldado", preparationState: asistida ? "pendiente" : "validado", incorporationState: "pendiente",
        evidence: asistida ? [] : [{ bloque_id: "T1", inicio: 8, fin: 15, fragmento: "valor 7" }],
        editor: { kind: "date_dmy" },
      }],
    })
    if (path === textUrl) return Response.json({ schemaVersion: "1.1", blockId: "T1", order: 1, text: block })
    if (path === run + "/review" || path === run + "/review/commands") {
      const fixture = revisionCase("initial").response
      const changed = init?.method === "POST"
      if (changed) expect(JSON.parse(String(init.body))).toEqual(asistida ?
        { fieldId, expectedVersion: 0, kind: "confirm_suggestion", suggestionOrigin: origin } :
        { fieldId, expectedVersion: 0, kind: "accept" })
      const version = Number(changed)
      const review = {
        ...fixture, schemaVersion: versionResultado, version, executionId: "abc",
        fields: [{ ...fixture.fields[2], fieldId, state: changed ? "accepted" : "pending" }],
        reviewedSet: { ...fixture.reviewedSet, schemaVersion: versionResultado, executionId: "abc", reviewVersion: version,
          base: { ...fixture.reviewedSet.base, preparationVersion: versionResultado } },
      }
      return Response.json(changed ? { review, changed, invalidatedFieldIds: [] } : review)
    }
    throw new Error(`Petición inesperada ${path}`)
  })
  vi.stubGlobal("fetch", api)
  render(<App service={createHttpService()} />)
  const user = userEvent.setup()
  await user.click(await screen.findByRole("button", { name: "Pegar texto" }))
  const input = screen.getByRole("textbox", { name: "Texto pegado" })
  fireEvent.change(input, { target: { value: block + "AB" } })
  expect(screen.getByText("18 / 16 caracteres")).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Iniciar extracción" }).disabled).toBe(true)
  fireEvent.change(input, { target: { value: block } })
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))

  const original = await screen.findByRole("region", { name: "Texto original" })
  const citation = await screen.findByRole("button", {
    name: asistida ? /Abrir contexto de texto.*T1/i : /Abrir evidencia.*Bloque T1/i,
  })
  citation.focus()
  await user.keyboard("{Enter}")
  if (asistida) {
    expect(original.querySelector("mark")).toBeNull()
    expect(document.activeElement).toBe(within(original).getByRole("heading", { name: "Texto original" }))
  } else {
    expect(within(original).getByText("valor 7").tagName).toBe("MARK")
  }
  expect(original.querySelector("pre")?.textContent).toBe(block)
  await user.click(within(original).getByRole("button", { name: asistida ? "Volver al contexto" : "Volver a la evidencia" }))
  expect(document.activeElement).toBe(citation)
  await user.click(screen.getByRole("button", { name: asistida ? "Confirmar sugerencia 1" : "Aceptar" }))
  await screen.findByText("1 de 1 variables revisadas")
})

test("una posición incorrecta conserva el original como texto y deja la cita sin resaltado", async () => {
  const { TextViewer } = await import("../viewer/TextViewer")
  const text = "😀 valor 7\n<b>valor 7</b>"
  render(<TextViewer block={{ id: "T1", read: async () => text }}
    highlight={{ evidence: { bloque_id: "T1", inicio: 1, fin: 8, fragmento: "valor 7" } }} />)
  const viewer = screen.getByRole("region", { name: "Texto original" })
  await within(viewer).findByText("Ubicación no disponible.")
  expect(viewer.querySelector("mark")).toBeNull()
  expect(viewer.querySelector("b")).toBeNull()
  expect(viewer.querySelector("pre")?.textContent).toBe(text)
})

test("avanza con teclado desde una cita textual a una variable sin evidencia y conserva el original", async () => {
  const block = "😀\nCita del primer campo: valor 7.\nSin mención para el segundo.\nCita del tercero: esquema Alfa."
  const firstQuote = "valor 7"
  const lastQuote = "esquema Alfa"
  const firstStart = Array.from(block.slice(0, block.indexOf(firstQuote))).length
  const lastStart = Array.from(block.slice(0, block.indexOf(lastQuote))).length
  const run = "/api/executions/abc"
  const textUrl = run + "/text-blocks/T1"
  const initial = structuredClone(revisionCase("initial").response)
  initial.schemaVersion = "1.1"
  initial.executionId = "abc"
  initial.reviewedSet.schemaVersion = "1.1"
  initial.reviewedSet.executionId = "abc"
  initial.reviewedSet.base.preparationVersion = "1.1"
  initial.fields.forEach((field, index) => { field.fieldId = pilotFieldIds[index] })
  const resultFixture = structuredClone(revisionCase("result").response)
  const fields = resultFixture.fields.map((field, index) => ({
    ...field, id: pilotFieldIds[index], label: `Campo ${index + 1}`,
    value: index === 1 ? null : field.value,
    displayValue: index === 1 ? null : field.displayValue,
    clinicalResults: [],
    evidence: index === 0 ? [{ bloque_id: "T1", inicio: firstStart, fin: firstStart + firstQuote.length, fragmento: firstQuote }] :
      index === 1 ? [] : [{ bloque_id: "T1", inicio: lastStart, fin: lastStart + lastQuote.length, fragmento: lastQuote }],
  }))
  const api = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === "/api/session") return Response.json({ token: "sintetico", expiresIn: 1800 })
    if (path.startsWith("/api/presentation?version=1.1")) return Response.json({
      schemaVersion: "1.1", incorporationEnabled: false, fieldIds: pilotFieldIds,
      uploadFieldIds: pilotFieldIds, examples: [],
      text: { maxCodePoints: 1000, inferenceMaxCodePoints: 1000 },
    })
    if (path === "/api/executions/text") {
      expect(JSON.parse(String(init?.body))).toEqual({
        schemaVersion: "1.1", fieldIds: pilotFieldIds, singlePatient: true, text: block,
      })
      return Response.json({ id: "abc", state: "completada" }, { status: 202 })
    }
    if (path === run + "/result") return Response.json({
      schemaVersion: "1.1", modality: "texto_pegado", textBlocks: [{ blockId: "T1", order: 1, textUrl }],
      issues: [], fields,
    })
    if (path === textUrl) return Response.json({ schemaVersion: "1.1", blockId: "T1", order: 1, text: block })
    if (path === run + "/review") return Response.json(initial)
    if (path === run + "/review/commands") {
      const body = JSON.parse(String(init?.body))
      expect(body).toMatchObject({ fieldId: pilotFieldIds[0], kind: "accept", expectedVersion: 0 })
      const review = structuredClone(initial)
      review.version = 1
      review.fields[0].state = "accepted"
      review.reviewedSet.reviewVersion = 1
      return Response.json({ changed: true, invalidatedFieldIds: [], review })
    }
    throw new Error(`Petición inesperada ${path}`)
  })
  vi.stubGlobal("fetch", api)
  render(<App service={createHttpService()} />)
  const user = userEvent.setup()
  await user.click(await screen.findByRole("button", { name: "Pegar texto" }))
  fireEvent.change(screen.getByRole("textbox", { name: "Texto pegado" }), { target: { value: block } })
  await user.click(screen.getByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))

  const original = await screen.findByRole("region", { name: "Texto original" })
  await waitFor(() => {
    expect(original.querySelector("pre")?.textContent).toBe(block)
    expect(original.querySelector("mark")?.textContent).toBe(firstQuote)
  })
  const first = await screen.findByRole("button", { name: /Aceptar/ })
  first.focus()
  await user.keyboard("{Enter}")
  const next = await screen.findByRole("button", { name: "Seleccionar variable Campo 2" })
  expect(document.activeElement).toBe(next)
  expect(within(original).queryByRole("button", { name: /Volver a la evidencia/ })).toBeNull()
  expect(original.querySelector("pre")?.textContent).toBe(block)
  expect(original.querySelector("mark")).toBeNull()
})
