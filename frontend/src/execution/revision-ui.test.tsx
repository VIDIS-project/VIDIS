import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "../App"
import type { Result } from "../review/contract"
import { pilotFieldIds } from "../variables/catalog"
import { createHttpService } from "./http-service"
import { revisionCase } from "./revision-test-fixtures"

const loadPdf = vi.hoisted(() => vi.fn((_url: string, _authorization?: string) =>
  ({ promise: new Promise(() => {}), destroy: async () => {} })))
vi.mock("../viewer/pdf-engine", () => ({ loadPdf, inspectPdfPages: async () => 1 }))
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  loadPdf.mockClear()
})

function transport(review: (method: string, body: unknown) => Response | Promise<Response>,
  result: Result = revisionCase("result").response, close = () => new Response(null, { status: 204 }),
  csv?: (path: string, body: unknown) => Response | Promise<Response>) {
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    if (path === "/api/session") return Response.json({ token: "sintetico", expiresIn: 1800 })
    if (path === "/api/presentation?version=1.1") return Response.json({ version: 1, incorporationEnabled: false,
      fieldIds: pilotFieldIds, examples: [{ id: "sintetico", title: "Revisión sintética", filename: "sintetico.pdf" }] })
    if (path === "/api/executions") return Response.json({ id: "run-sintetico", state: "completada" })
    if (method === "DELETE") return close()
    if (path.endsWith("/result")) return Response.json(result)
    const body = init?.body ? JSON.parse(String(init.body)) : null
    if (path.includes("/csv") || path.includes("/research-csv")) return csv?.(path, body) ?? Response.json({
      available: false, reason: "empty_reviewed_set", message: "La revisión vigente no contiene asignaciones proponibles aprobadas.",
      version: 0, format: null, destination: null, operations: [], contextFields: [],
    })
    if (path.endsWith("/redcap")) return Response.json({
      available: false, updateAvailable: false, creation: null, reason: "redcap_not_configured", message: "La actualización sintética no está configurada.",
      version: 0, destination: null, operations: [], contextFields: [],
    })
    return review(method, body)
  })
  vi.stubGlobal("fetch", fetcher)
  return fetcher
}

const example = (name: Parameters<typeof revisionCase>[0]) => {
  const { status, response } = revisionCase(name)
  return Response.json(response, { status })
}

async function start() {
  render(<App service={createHttpService()} />)
  const user = userEvent.setup()
  await user.click(await screen.findByRole("button", { name: "Usar un ejemplo" }))
  await user.click(await screen.findByRole("checkbox", { name: /único paciente/ }))
  await user.click(screen.getByRole("button", { name: "Iniciar extracción" }))
  await screen.findByRole("heading", { name: "Resultados de extracción" })
  return user
}

const field = (name: string) => within(screen.getByRole("article", { name: new RegExp(name, "i") }))

test("conserva el borrador y foco con un conflicto y un 422; avanza solo tras confirmar un cambio", async () => {
  let reads = 0
  let writes = 0
  const fetcher = transport((method, body) => {
    if (method === "GET") return example(reads++ ? "resync" : "initial")
    expect(body).toMatchObject({
      fieldId: "fecha_hito", kind: "correct", expectedVersion: writes, value: { kind: "date_dmy", value: "31/02/2000" },
    })
    return example(writes++ ? "invalidDate" : "staleVersion")
  })
  const user = await start()
  const date = field("Fecha del hito")
  await user.click(date.getByRole("button", { name: "Corregir" }))
  const editor = date.getByRole<HTMLInputElement>("textbox", { name: "Fecha corregida" })
  expect(document.activeElement).toBe(editor)
  await user.type(editor, "31/02/2000")
  await user.tab()
  const save = date.getByRole("button", { name: "Guardar decisión" })
  expect(document.activeElement).toBe(save)
  await user.keyboard("{Enter}")
  expect((await date.findByRole("alert")).textContent).toContain("ha cambiado")
  expect(document.activeElement).toBe(save)
  expect(editor.value).toBe("31/02/2000")
  expect(writes).toBe(1)
  await user.keyboard("{Enter}")
  expect((await date.findByText("Introduce una fecha de calendario válida.")).getAttribute("role")).toBe("alert")
  expect(document.activeElement).toBe(save)
  expect(editor.value).toBe("31/02/2000")
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(2)
  expect(date.getByText("Por revisar")).toBeTruthy()
})

test("compara alternativas y abre la cita del PDF homónimo por ID sin guardar una decisión", async () => {
  const result = structuredClone(revisionCase("result").response)
  const date = result.fields[2]
  const clinical = date.clinicalResults[0]
  date.clinicalState = clinical.state = "contradictorio"
  clinical.relations[0].kind = "contradiccion"
  clinical.mentions[1].polarity = "negada"
  const secondMentionEvidence = clinical.mentions[1].evidence[0]
  const secondEvidence = date.evidence[1]
  if (!("documentIds" in clinical.coverage) || !("documento_id" in secondMentionEvidence) ||
    !("documento_id" in secondEvidence)) throw new Error("Se esperaba la fixture PDF")
  clinical.coverage.documentIds.push("D2")
  secondMentionEvidence.documento_id = secondEvidence.documento_id = "D2"
  result.documents.push({ ...result.documents[0], id: "D2", pdfUrl: "/api/executions/run-sintetico/documents/D2" })
  const fetcher = transport(() => example("initial"), result)
  const user = await start()
  const variable = field("Fecha del hito")
  expect(variable.getByText("Selección temporal pendiente.")).toBeTruthy()
  expect(variable.getByText("Negada")).toBeTruthy()
  expect(variable.getByText(/2024-06-15.*día/i)).toBeTruthy()
  expect(variable.getByText(/Contradicción entre las alternativas 1 y 2/i)).toBeTruthy()
  const evidence = variable.getByRole("button", { name: /evidencia de alternativa 2.*sintetico.pdf.*página 1/ })
  evidence.focus()
  await user.keyboard("{Enter}")
  expect(loadPdf).toHaveBeenLastCalledWith(result.documents[1].pdfUrl, "Bearer sintetico", expect.any(Function))
  expect(evidence.getAttribute("aria-pressed")).toBe("true")
  expect(variable.getByText("Sin propuesta")).toBeTruthy()
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(0)
})

test.each([false, true])("muestra grados experimentales y conserva sus citas tras corregir (alternativas: %s)", async multiple => {
  const result = structuredClone(revisionCase("result").response)
  const grade = result.fields[2]
  grade.label = "Grado CTCAE Diarrea"
  grade.editor = { ...grade.editor!, kind: "dropdown", options: { "2": "2", "555": "No disponible" }, absenceCodes: ["555"] }
  grade.preparationState = "pendiente"
  grade.clinicalState = "respaldado"
  grade.reason = "La preparación de destino está pendiente por configuración."
  const clinical = grade.clinicalResults[0]
  clinical.state = "respaldado"
  clinical.reason = null
  clinical.relations = []
  clinical.temporalSelectionPending = false
  clinical.mentions = [{
    ...clinical.mentions[0], role: "candidato", polarity: "afirmada", temporality: "Segunda línea, ciclo 3",
    value: { kind: "text", value: "2" },
  }]
  if (multiple) {
    const original = clinical.mentions[0]
    clinical.temporalSelectionPending = true
    clinical.mentions.push({ ...original, mentionId: "M-ciclo-4", temporality: "Segunda línea, ciclo 4",
      evidence: original.evidence.map(quote => ({ ...quote, fragmento: "Ciclo 4: diarrea CTCAE grado 2." })),
    })
  }
  const snapshot = structuredClone(revisionCase("initial").response)
  transport((method, command) => {
    if (method === "GET") return Response.json(snapshot)
    expect(command).toEqual({ fieldId: grade.id, kind: "correct", expectedVersion: 0, value: { kind: "code", value: "2" } })
    snapshot.version = snapshot.reviewedSet.reviewVersion = 1
    snapshot.fields = snapshot.fields.map(item => item.fieldId === grade.id ? { ...item, state: "corrected" } : item)
    snapshot.decisions = [{
      fieldId: grade.id, kind: "correct", originalValue: null, value: { kind: "code", value: "2" }, displayValue: "2",
      originalOrigins: [], source: "humana", actor: "sintetico", decidedAt: "2026-12-08T12:00:00Z", version: 1,
    }]
    return Response.json({ changed: true, invalidatedFieldIds: [], review: snapshot })
  }, result)
  const user = await start()
  const variable = field("Grado CTCAE Diarrea")
  const visible = within(variable.getByRole("region", { name: multiple ? "Alternativas clínicas" : "Menciones clínicas" }))
  expect(visible.getAllByText("2")).toHaveLength(multiple ? 2 : 1)
  const quotes = visible.getAllByRole("button", { name: /abrir evidencia de (mención|alternativa)/i })
  for (const quote of quotes) {
    await user.click(quote)
    expect(quote.getAttribute("aria-pressed")).toBe("true")
  }
  expect(variable.queryByRole("button", { name: "Aceptar" })).toBeNull()
  expect(variable.getByRole("button", { name: "Confirmar vacío" })).toBeTruthy()
  await user.click(variable.getByRole("button", { name: "Corregir" }))
  expect(variable.queryByRole("option", { name: "No disponible" })).toBeNull()
  await user.selectOptions(variable.getByRole("combobox"), "2")
  await user.click(variable.getByRole("button", { name: "Guardar decisión" }))
  expect(await variable.findByText("Corrección humana")).toBeTruthy()
  expect(visible.getByText(/Segunda línea, ciclo 3/)).toBeTruthy()
  if (multiple) {
    expect(visible.getByText(/Segunda línea, ciclo 4/)).toBeTruthy()
    expect(variable.getByText("Selección temporal pendiente.")).toBeTruthy()
  }
})

test("distingue No de Sin determinar y muestra por qué se invalidó una aprobación", async () => {
  const userTransport = transport((method, body) => {
    if (method === "GET") return example("initial")
    if (JSON.stringify(body).includes("usos_material")) return example("acceptPartial")
    expect(body).toEqual({ fieldId: "material_presente", kind: "correct", expectedVersion: 1, value: { kind: "code", value: "0" } })
    return example("invalidateDependent")
  })
  const user = await start()
  const uses = field("Usos del material")
  expect(within(uses.getByRole("group", { name: "Revisión" })).getByRole<HTMLInputElement>("radio", { name: "No" }).checked).toBe(true)
  expect(within(uses.getByRole("group", { name: "Archivo" })).getByRole<HTMLInputElement>("radio", { name: "Sin determinar" }).checked).toBe(true)
  await user.click(uses.getByRole("button", { name: "Confirmar revisión" }))
  await uses.findByText("Confirmada")
  const material = field("Material presente")
  await user.click(material.getByRole("button", { name: "Corregir" }))
  await user.selectOptions(material.getByRole("combobox", { name: "Valor corregido" }), "0")
  await user.click(material.getByRole("button", { name: "Guardar decisión" }))
  await material.findByText("Corrección humana")
  expect(uses.getByText(/invalidada.*Material presente/)).toBeTruthy()
  expect(uses.getByText("Excluida")).toBeTruthy()
  expect(document.activeElement).toBe(uses.getByRole("button", { name: /Seleccionar variable/ }))
  expect(userTransport.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(2)
})

test("guardar una corrección ya la confirma y no ofrece aceptar el valor automático", async () => {
  const fetcher = transport((method, command) => {
    if (method === "GET") return example("resync")
    if (command && typeof command === "object" && "kind" in command && command.kind === "undo") {
      const { review } = revisionCase("invalidateDependent").response
      return Response.json({ changed: true, invalidatedFieldIds: [], review: {
        ...review, version: 3, decisions: [], reviewedSet: { ...review.reviewedSet, reviewVersion: 3, assignments: [] },
        fields: review.fields.map(item => item.fieldId === "material_presente" ? { ...item, state: "pending" } : item),
      } })
    }
    return example("invalidateDependent")
  })
  const user = await start()
  const material = field("Material presente")
  await user.click(material.getByRole("button", { name: "Corregir" }))
  await user.selectOptions(material.getByRole("combobox", { name: "Valor corregido" }), "0")
  await user.click(material.getByRole("button", { name: "Guardar decisión" }))
  await material.findByText("Corrección humana")
  expect(material.getByText("Corregida")).toBeTruthy()
  expect(material.queryByRole("button", { name: "Aceptar" })).toBeNull()
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(1)

  await user.click(material.getByRole("button", { name: "Deshacer" }))
  await material.findByRole("button", { name: "Aceptar" })
})

test("envía códigos y decimales textuales, texto literal y el mapa completo de casillas", async () => {
  const result = structuredClone(revisionCase("result").response)
  const initial = structuredClone(revisionCase("initial").response)
  const template = result.fields[2]
  const editor = template.editor!
  const exactCode = "9007199254740993"
  const exactDecimal = "9007199254740993.000000000001"
  const syntheticText = "  Texto sintético; literal.  "
  const kinds = [
    { id: "cantidad", label: "Cantidad sintética", kind: "number", value: exactDecimal },
    { id: "cantidad_pequena", label: "Cantidad pequeña", kind: "number", value: 2 ** -40 },
    { id: "nota", label: "Nota sintética", kind: "text", value: syntheticText },
    { id: "radio", label: "Radio sintética", kind: "radio", value: exactCode },
    { id: "lista", label: "Lista sintética", kind: "dropdown", value: exactCode },
    { id: "calculado", label: "Valor calculado", kind: "calc", value: null },
    { id: "descriptivo", label: "Texto descriptivo", kind: "descriptive", value: null },
  ] as const
  for (const { id, label, kind, value } of kinds) {
    const coded = kind === "radio" || kind === "dropdown"
    result.fields.push({
      ...template, id, label, value, displayValue: value === null ? null : String(value), reason: null, clinicalResults: [], evidence: [],
      preparationState: value === null ? "no_es_campo_de_entrada" : "validado",
      editor: { ...editor, kind, options: coded ? { [exactCode]: "Opción exacta", "-99": "Ausencia reservada" } : null,
        absenceCodes: coded ? ["-99"] : [] },
    })
    initial.fields.push({ ...initial.fields[2], fieldId: id, validation: value === null ? "sin_valor" : "validado" })
  }
  const commands: unknown[] = []
  transport((method, command) => {
    if (method === "GET") return Response.json(initial)
    commands.push(command)
    return example("invalidDate")
  }, result)
  const user = await start()
  for (const { id, label, kind, value } of kinds) {
    const variable = field(label)
    const expectedValue = id === "cantidad_pequena" ? "0.0000000000009094947017729282379150390625" : value
    const open = variable.queryByRole("button", { name: "Corregir" })
    if (value === null) {
      expect(open).toBeNull()
      continue
    }
    await user.click(open!)
    if (kind === "radio" || kind === "dropdown") {
      const control = variable.getByRole<HTMLSelectElement>("combobox", { name: "Valor corregido" })
      expect(control.value).toBe(exactCode)
      expect(variable.queryByRole("option", { name: "Ausencia reservada" })).toBeNull()
    } else {
      expect(variable.getByRole<HTMLInputElement>("textbox").value).toBe(expectedValue)
    }
    await user.click(variable.getByRole("button", { name: "Guardar decisión" }))
    await variable.findByRole("alert")
    expect(commands.at(-1)).toEqual({ kind: "correct", fieldId: id, expectedVersion: 0,
      value: { kind: kind === "radio" || kind === "dropdown" ? "code" : kind, value: expectedValue } })
    await user.click(variable.getByRole("button", { name: "Cancelar" }))
  }

  const uses = field("Usos del material")
  const register = within(uses.getByRole("group", { name: "Registro" }))
  await user.click(register.getByRole("radio", { name: "No" }))
  await user.click(uses.getByRole("button", { name: "Confirmar revisión" }))
  await uses.findByRole("alert")
  expect(commands.at(-1)).toEqual({ kind: "correct", fieldId: "usos_material", expectedVersion: 0,
    value: { kind: "checkbox", options: { "2": "no", "6": "no", "8": "sin_determinar" } } })
})

test("cada pulsación doble envía un comando y cerrar durante el envío descarta la respuesta", async () => {
  let complete!: (response: Response) => void
  const post = new Promise<Response>(resolve => { complete = resolve })
  const fetcher = transport(method => method === "GET" ? example("initial") : post)
  const user = await start()
  const accept = field("Usos del material").getByRole("button", { name: "Confirmar revisión" })
  await user.dblClick(accept)
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(1)
  expect(accept.getAttribute("aria-disabled")).toBe("true")
  expect(screen.getByText(/Guardando decisión.*Usos del material/)).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
  complete(example("acceptPartial"))
  await screen.findByRole("heading", { name: "Nueva extracción" })
  expect(screen.queryByRole("article")).toBeNull()
})

test("un 401 durante la revisión descarta resultado, editor y PDF sin abrir sesión automáticamente", async () => {
  const fetcher = transport(method => method === "GET" ? example("initial") : example("expired"))
  const user = await start()
  await user.click(field("Fecha del hito").getByRole("button", { name: "Confirmar vacío" }))
  expect((await screen.findByRole("alert")).textContent).toContain("La sesión ya no está disponible")
  expect(screen.queryByRole("region", { name: "Visor PDF" })).toBeNull()
  expect(screen.queryByRole("article")).toBeNull()
  expect(fetcher.mock.calls.filter(([url]) => url === "/api/session")).toHaveLength(1)
})

test("presenta exclusivamente el conjunto confirmado por el servidor y su versión", async () => {
  transport((method, command) => {
    if (method === "GET") return example("initial")
    if (JSON.stringify(command).includes("usos_material")) return example("acceptPartial")
    return example("invalidateDependent")
  })
  const user = await start()
  const summary = async () => {
    await user.click(screen.getByRole("button", { name: "Ver resumen" }))
    return within(screen.getByRole("region", { name: "Conjunto revisado" }))
  }

  let proposed = await summary()
  expect(proposed.getByText("Versión 0")).toBeTruthy()
  expect(proposed.getByText("Todavía no hay asignaciones proponibles.")).toBeTruthy()
  expect(proposed.queryByText("Material presente")).toBeNull()

  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  await user.click(field("Usos del material").getByRole("button", { name: "Confirmar revisión" }))
  await field("Usos del material").findByText("Confirmada")
  proposed = await summary()
  expect(proposed.getByText("Versión 1")).toBeTruthy()
  expect(proposed.getByText("Usos del material")).toBeTruthy()
  expect(proposed.getByText("Registro (2)")).toBeTruthy()
  expect(proposed.getByText("1 · Sí")).toBeTruthy()
  expect(proposed.getByText("Revisión (6)")).toBeTruthy()
  expect(proposed.getByText("0 · No")).toBeTruthy()
  expect(proposed.queryByText(/Archivo/)).toBeNull()
  expect(proposed.queryByText("Material presente")).toBeNull()

  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  const material = field("Material presente")
  await user.click(material.getByRole("button", { name: "Corregir" }))
  await user.selectOptions(material.getByRole("combobox", { name: "Valor corregido" }), "0")
  await user.click(material.getByRole("button", { name: "Guardar decisión" }))
  await material.findByText("Corrección humana")
  proposed = await summary()
  expect(proposed.getByText("Versión 2")).toBeTruthy()
  expect(proposed.getByText("0")).toBeTruthy()
  expect(proposed.getByText("Corrección humana")).toBeTruthy()
  expect(proposed.queryByText("Usos del material")).toBeNull()
  const statuses = within(screen.getByRole("region", { name: "Variables de la ejecución" }))
  expect(statuses.getByText(/invalidada.*Material presente/)).toBeTruthy()
  expect(statuses.getByText("Pendiente de incorporación")).toBeTruthy()
  expect(statuses.getByText("Excluida")).toBeTruthy()
})

test("cuenta un vacío confirmado entre los aceptados sin asignación", async () => {
  const kind = "leave_empty"
  const snapshot = structuredClone(revisionCase("initial").response)
  const fieldId = "fecha_hito"
  transport((method, body) => {
    if (method === "GET") return Response.json(snapshot)
    expect(body).toEqual({ fieldId, kind, expectedVersion: 0 })
    return Response.json({
      changed: true, invalidatedFieldIds: [],
      review: {
        ...snapshot, version: 1, reviewedSet: { ...snapshot.reviewedSet, reviewVersion: 1 },
        fields: snapshot.fields.map(item => item.fieldId !== fieldId ? item : { ...item, state: "empty" }),
        decisions: [{ fieldId, kind: "leave_empty", originalValue: null, value: null, displayValue: null,
          originalOrigins: [], source: "humana", actor: "sintetico", decidedAt: "2026-12-04T20:00:00Z", version: 1 }],
      },
    })
  })
  const user = await start()
  await user.click(field("Fecha del hito").getByRole("button", { name: "Confirmar vacío" }))
  await field("Fecha del hito").findByText("Vacío confirmado")
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  const total = screen.getByText("Aceptados").parentElement!
  expect(within(total).getByText("1", { exact: true })).toBeTruthy()
  expect(screen.getByText(/1 vacío confirmado/)).toBeTruthy()
  const proposed = within(screen.getByRole("region", { name: "Conjunto revisado" }))
  expect(proposed.getByText("Todavía no hay asignaciones proponibles.")).toBeTruthy()
  expect(proposed.queryByText("Fecha del hito")).toBeNull()
})

test("conserva el documento y la evidencia elegidos al volver del resumen", async () => {
  transport(() => example("initial"))
  const user = await start()
  const date = field("Fecha del hito")
  const quote = date.getByRole("button", { name: /evidencia de alternativa 2/ })
  await user.click(quote)
  const originalLoads = loadPdf.mock.calls.length
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  expect(quote.getAttribute("aria-pressed")).toBe("true")
  expect(loadPdf).toHaveBeenCalledTimes(originalLoads)
})

test("si se pierde la confirmación, bloquea el envío hasta consultar el servidor", async () => {
  let reads = 0
  let writes = 0
  transport(method => {
    if (method === "POST") {
      ++writes
      throw new Error("Conexión perdida")
    }
    if (++reads === 1) return example("initial")
    if (reads === 2) throw new Error("Conexión perdida")
    return example("resync")
  })
  const user = await start()
  const uses = field("Usos del material")
  const button = uses.getByRole("button", { name: "Confirmar revisión" })
  await user.click(button)
  await uses.findByRole("alert")
  expect(button.getAttribute("aria-disabled")).toBe("true")
  await user.click(button)
  expect(writes).toBe(1)
  await user.click(screen.getByRole("button", { name: "Actualizar revisión" }))
  await uses.findByText("Confirmada")
  expect(reads).toBe(3)
  expect(writes).toBe(1)
})

test.each([true, false])("un cierre incierto oculta la vista clínica y exige consultar el servidor (eliminada: %s)", async deleted => {
  let reads = 0
  let writes = 0
  const fetcher = transport(method => {
    if (method === "POST") {
      ++writes
      return example("acceptPartial")
    }
    if (++reads === 1) return example("initial")
    return example(deleted ? "deletedOrForeign" : "resync")
  }, undefined, () => { throw new Error("Respuesta de cierre perdida") })
  const user = await start()
  await user.click(field("Usos del material").getByRole("button", { name: "Confirmar revisión" }))
  await field("Usos del material").findByText("Confirmada")
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  expect(screen.getByRole("region", { name: "Conjunto revisado" })).toBeTruthy()

  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
  expect((await screen.findByRole("alert")).textContent).toContain("No se pudo confirmar el cierre")
  expect(screen.queryByRole("region", { name: "Conjunto revisado" })).toBeNull()
  expect(screen.queryByRole("region", { name: "Variables extraídas" })).toBeNull()
  expect(screen.queryByRole("region", { name: "Visor PDF" })).toBeNull()
  expect(screen.queryByRole("button", { name: "Volver a resultados" })).toBeNull()
  expect(writes).toBe(1)

  await user.click(screen.getByRole("button", { name: "Actualizar revisión" }))
  if (deleted) {
    await screen.findByRole("heading", { name: "Nueva extracción" })
    expect(screen.queryByRole("article")).toBeNull()
  } else {
    expect(within(await screen.findByRole("region", { name: "Conjunto revisado" })).getByText("Versión 1")).toBeTruthy()
    expect(screen.queryByText(/No se pudo confirmar el cierre/)).toBeNull()
    await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
    expect(screen.queryByRole("alert")).toBeNull()
    const accept = field("Material presente").getByRole("button", { name: "Aceptar" })
    expect(accept.getAttribute("aria-disabled")).toBe("false")
  }
  expect(reads).toBe(2)
  expect(fetcher.mock.calls.filter(([url, init]) => url.endsWith("run-sintetico") && init?.method === "DELETE")).toHaveLength(1)
})


test("descarga el CSV de investigación desde el resumen tras confirmar la vista previa", async () => {
  const csv = "variable,valor,codigo,estado_revision,estado_clinico,alcance\r\n"
  const saved = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe("cu04-investigacion.csv")
  })
  const blobUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:investigacion-sintetica")
  const downloaded = vi.fn()
  const previewId = "A".repeat(32)
  try {
    transport(() => example("resync"), undefined, undefined, (path, body) => {
      if (path.endsWith("/research-csv/preview")) {
        expect(body).toEqual({ expectedVersion: 1 })
        return Response.json({ previewId, version: 1, csv })
      }
      if (path.endsWith("/research-csv/download")) {
        downloaded(body)
        if (downloaded.mock.calls.length === 1) {
          return Response.json({ detail: { code: "csv_preview_conflict", message: "La vista previa ha cambiado." } }, { status: 409 })
        }
        return new Response(csv, { headers: { "Content-Type": "text/csv; charset=utf-8" } })
      }
      return Response.json({ available: false, version: 1, message: "Destino sin configurar." })
    })
    const user = await start()
    await user.click(screen.getByRole("button", { name: "Ver resumen" }))
    const panel = within(screen.getByRole("region", { name: "CSV de investigación" }))
    const preview = panel.getByRole("button", { name: "Previsualizar CSV" })
    await user.click(preview)
    expect((await panel.findByLabelText("Vista previa del CSV de investigación")).textContent).toBe(csv)
    expect(downloaded).not.toHaveBeenCalled()
    await user.click(panel.getByRole("button", { name: "Descargar CSV de investigación" }))
    expect((await panel.findByRole("alert")).textContent).toBe("La vista previa ha cambiado.")
    expect(panel.queryByLabelText("Vista previa del CSV de investigación")).toBeNull()
    expect(saved).not.toHaveBeenCalled()
    await user.click(preview)
    await user.click(await panel.findByRole("button", { name: "Descargar CSV de investigación" }))
    expect(downloaded.mock.calls).toEqual([[{ previewId }], [{ previewId }]])
    expect(saved).toHaveBeenCalledOnce()
    expect(await (blobUrl.mock.calls[0][0] as Blob).text()).toBe(csv)
    await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
    expect(screen.queryByRole("region", { name: "CSV de investigación" })).toBeNull()
  } finally {
    saved.mockRestore()
    blobUrl.mockRestore()
  }
})

test("previsualiza la operación y descarga solo el Blob confirmado para la versión vigente", async () => {
  const csv = "id_ficticio,visita,uso_2,uso_6\r\nF001,basal,1,0\r\n"
  const confirmed = vi.fn()
  const save = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
  const makeUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:csv-sintetico")
  try {
    transport(() => example("resync"), undefined, undefined, (path, body) => {
      if (path.endsWith("/preview")) {
        expect(body).toEqual({ expectedVersion: 1, operation: "actualizacion",
          context: { record: "F001", event: "basal" }, identityConfirmed: true })
        return Response.json({ previewId: "vista-ficticia", version: 1, operation: "actualizacion",
          destination: "Proyecto ficticio", format: "csv-sintetico-v1", csv })
      }
      if (path.endsWith("/download")) {
        confirmed(body)
        if (confirmed.mock.calls.length === 1) throw new TypeError("transporte interrumpido")
        return new Response(csv, { headers: { "Content-Type": "text/csv; charset=utf-8",
          "X-CU04-CSV-Status": "pendiente_importacion_manual" } })
      }
      return Response.json({
        available: true, reason: null, message: null, version: 1, format: "csv-sintetico-v1",
        destination: "Proyecto ficticio", operations: ["actualizacion"],
        contextFields: [{ key: "record", column: "id_ficticio" }, { key: "event", column: "visita" }],
      })
    })
    const user = await start()
    await user.click(screen.getByRole("button", { name: "Ver resumen" }))
    const panel = within(await screen.findByRole("region", { name: "Exportación CSV" }))
    await user.type(await panel.findByRole("textbox", { name: "id_ficticio" }), "F001")
    await user.type(panel.getByRole("textbox", { name: "visita" }), "basal")
    await user.selectOptions(panel.getByRole("combobox", { name: "Operación" }), "actualizacion")
    await user.click(panel.getByRole("checkbox", { name: /He verificado/ }))
    await user.click(panel.getByRole("button", { name: "Preparar vista previa" }))
    expect((await panel.findByLabelText("Vista previa del CSV")).textContent).toBe(csv)
    expect(panel.getByText("Proyecto ficticio")).toBeTruthy()
    expect(confirmed).not.toHaveBeenCalled()
    await user.click(panel.getByRole("button", { name: "Confirmar y descargar CSV" }))
    expect((await panel.findByRole("alert")).textContent).toBe("No se pudo contactar con el servidor local.")
    expect(save).not.toHaveBeenCalled()
    await user.click(panel.getByRole("button", { name: "Confirmar y descargar CSV" }))
    expect(confirmed.mock.calls).toEqual([[{ previewId: "vista-ficticia" }], [{ previewId: "vista-ficticia" }]])
    expect(await panel.findByText("Pendiente de importación manual.")).toBeTruthy()
    expect(makeUrl).toHaveBeenCalledOnce()
    const [[download]] = makeUrl.mock.calls
    expect((download as Blob).type.split(";")[0]).toBe("text/csv")
    expect(await (download as Blob).text()).toBe(csv)
    expect(save).toHaveBeenCalledOnce()
  } finally {
    makeUrl.mockRestore()
    save.mockRestore()
  }
})


test("retira la vista previa en conflicto y la disponibilidad caducada al cerrar", async () => {
  let version = 1
  const fetcher = transport(() => version === 1 ? example("resync") :
    Response.json(revisionCase("invalidateDependent").response.review), undefined, undefined, (path, body) => {
    if (path.endsWith("/download")) {
      expect(body).toEqual({ previewId: "vista-v1" })
      return Response.json({ detail: { code: "csv_preview_conflict", message: "La vista previa ha cambiado." } }, { status: 409 })
    }
    if (path.endsWith("/preview")) {
      return Response.json({ previewId: "vista-v1", version: 1, operation: "actualizacion",
        destination: "Proyecto ficticio", format: "csv-sintetico-v1", csv: "id_ficticio,uso_2\r\nF001,1\r\n" })
    }
    return Response.json({ available: true, reason: null, message: null, version,
      destination: "Proyecto ficticio", format: "csv-sintetico-v1", operations: ["actualizacion"],
      contextFields: [{ key: "record", column: "id_ficticio" }] })
  })
  const user = await start()
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  const panel = within(await screen.findByRole("region", { name: "Exportación CSV" }))
  await user.type(await panel.findByRole("textbox", { name: "id_ficticio" }), "F001")
  await user.selectOptions(panel.getByRole("combobox", { name: "Operación" }), "actualizacion")
  await user.click(panel.getByRole("checkbox", { name: /He verificado/ }))
  await user.click(panel.getByRole("button", { name: "Preparar vista previa" }))
  await user.click(await panel.findByRole("button", { name: "Confirmar y descargar CSV" }))
  expect((await panel.findByRole("alert")).textContent).toBe("La vista previa ha cambiado.")
  expect(panel.queryByLabelText("Vista previa del CSV")).toBeNull()

  await user.click(screen.getByRole("button", { name: "Volver a resultados" }))
  version = 2
  await user.click(screen.getByRole("button", { name: "Ver resumen" }))
  await user.click(await screen.findByRole("button", { name: "Actualizar revisión" }))
  expect(await screen.findByText("Versión 2", { selector: "dd" })).toBeTruthy()
  await user.click(screen.getByRole("button", { name: "Cerrar ejecución" }))
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Descartar y cerrar" }))
  expect(screen.queryByRole("region", { name: "Exportación CSV" })).toBeNull()
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/download"))).toHaveLength(1)
})

test("presenta un código duplicado como omitido y conserva el valor de la corrección", async () => {
  const result = structuredClone(revisionCase("result").response)
  const code = result.fields[0]
  code.label = "Código secundario ficticio"
  code.editor!.kind = "text"
  code.value = code.displayValue = "0002"

  const snapshot = structuredClone(revisionCase("resync").response)
  const status = snapshot.fields[0]
  status.state = "corrected"
  status.validation = "sin_valor"
  status.incorporation.reason = "Se omite el valor por duplicidad literal con el antecedente."
  const decision = structuredClone(revisionCase("invalidateDependent").response.review.decisions[0])
  snapshot.decisions = [{
    ...decision, originalValue: { kind: "text", value: "0002" },
    value: { kind: "text", value: "0001" }, displayValue: "0001",
  }]
  snapshot.reviewedSet.assignments = []
  transport(() => Response.json(snapshot), result)

  const user = await start()
  const card = field(code.label)
  expect(card.getByText("Sin propuesta")).toBeTruthy()
  expect(card.getByText(/duplicidad literal/)).toBeTruthy()
  await user.click(card.getByText("Detalles técnicos"))
  expect(card.getByText(/Valor de la corrección.*0001/)).toBeTruthy()
})

test("muestra y permite aceptar el texto clínico con preparación de destino pendiente", async () => {
  const result = structuredClone(revisionCase("result").response)
  const initial = structuredClone(revisionCase("initial").response)
  const template = result.fields[2]
  const original = initial.fields[2]
  const definitions = [
    { id: "linea_qt_2", row: 369, label: "Linea QT 2", value: "Beta", literal: "Segunda línea: esquema Beta." },
    { id: "ciclos_qt_2", row: 370, label: "Ciclos QT 2", value: "4", literal: "Segunda línea: recibió 4 ciclos." },
    { id: "linea_qt_3", row: 375, label: "Linea QT 3", value: "Gamma", literal: "Tercera línea: esquema Gamma." },
    { id: "ciclos_qt_3", row: 376, label: "Ciclos QT 3", value: "2", literal: "Tercera línea: recibió 2 ciclos." },
  ]
  result.fields = definitions.map(({ id, row, label, value, literal }) => ({
    ...template, id, row, label, value, displayValue: value, clinicalState: "respaldado",
    preparationState: "pendiente", incorporationState: "pendiente", clinicalResults: [],
    editor: { ...template.editor!, kind: "text", maxLength: null },
    evidence: [{ ...template.evidence[0], fragmento: literal }],
  }))
  initial.fields = definitions.map(({ id }) => ({
    ...original, fieldId: id, validation: "validado",
    incorporation: { ...original.incorporation, state: "pendiente" },
  }))
  let review = initial
  transport((method, command) => {
    if (method === "GET") return Response.json(review)
    const definition = definitions[review.version]
    expect(command).toEqual({ kind: "accept", fieldId: definition.id, expectedVersion: review.version })
    const value = { kind: "text", value: definition.value } as const
    const version = review.version + 1
    review = { ...review, version,
      fields: review.fields.map(item => item.fieldId === definition.id ? { ...item, state: "accepted" } : item),
      decisions: [...review.decisions, {
        fieldId: definition.id, kind: "accept", value, originalValue: value, displayValue: definition.value,
        originalOrigins: [{ resultId: "C1", mentionId: "M1" }], source: "humana",
        actor: "ensayo", decidedAt: "2026-01-01T00:00:00Z", version,
      }],
      reviewedSet: { ...review.reviewedSet, reviewVersion: version, assignments: [] },
    }
    return Response.json({ changed: true, invalidatedFieldIds: [], review })
  }, result)

  const user = await start()
  for (const { label, value, literal } of definitions) {
    const variable = field(label)
    expect(variable.getByText(value, { exact: true })).toBeTruthy()
    await user.click(variable.getByText(literal, { exact: false }))
    await user.click(variable.getByText("Detalles técnicos"))
    expect(variable.getByText("Preparación:").textContent).toBe("Preparación: Pendiente de resolución o revisión")
    await user.click(variable.getByRole("button", { name: "Aceptar" }))
    await variable.findByText("Aceptada")
    expect(variable.getByText(literal, { exact: false })).toBeTruthy()
  }
})
