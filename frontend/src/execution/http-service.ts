import { createHttpSettings } from "../settings/http-settings"
import type { CollectionResult, Result, ReviewCommand, ReviewSnapshot, TextResult } from "../review/contract"
import { createRemoteReview, ReviewApiError } from "../review/remote-review"
import { demoCatalog, type CatalogGroup, type CollectionLimits, type PresentationCatalog, type TextLimits } from "../variables/catalog"
import type { RedcapUpdate } from "./redcap-update"
import type { CsvExport, ResearchCsvExport } from "./csv-export"
import type { Example, ExecutionDocument, ExecutionIssue, ExecutionService } from "./service"

interface Session {
  token: string
  expiresIn: number
}

interface LocalSession {
  token: string
  expiresAt: number
}

interface Presentation {
  version?: 1
  schemaVersion?: "1.1" | "1.2"
  collection?: CollectionLimits | null
  text?: TextLimits
  examples: readonly Example[]
  fieldIds: readonly string[]
  uploadFieldIds?: readonly string[]
  catalog?: CatalogGroup[]
  incorporationEnabled: false
}

interface Status {
  id: string
  state: "recibida" | "en_curso" | "completada" | "completada_con_incidencias" | "bloqueada" | "fallida"
  stage?: "documental" | "clinica" | "preparacion" | null
  issue?: ExecutionIssue
}

const stages = {
  documental: "Leyendo los documentos PDF…",
  clinica: "Interpretando el contenido clínico…",
  preparacion: "Preparando los valores del piloto…",
}

async function request(path: string, init: RequestInit = {}, token?: string) {
  const headers = new Headers(init.headers)
  if (token) headers.set("Authorization", `Bearer ${token}`)
  let response: Response
  try {
    const destination = new URL(path, document.baseURI)
    if (destination.origin !== window.location.origin || !/^https?:$/.test(destination.protocol) ||
      destination.username || destination.password) throw new Error("Destino fuera de la aplicación")
    // Con no-referrer, Fetch conserva Origin en las mutaciones con modo cors.
    // La URL se comprueba antes del envío y no se permiten redirecciones.
    response = await fetch(path, {
      signal: AbortSignal.timeout(10_000), ...init, headers,
      mode: "cors", credentials: "omit", cache: "no-store", redirect: "error", referrerPolicy: "no-referrer",
    })
  } catch {
    throw new Error("No se pudo contactar con el servidor local.")
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const message = typeof body?.detail?.message === "string" ? body.detail.message :
      "No se pudo contactar con el servidor local."
    throw new ReviewApiError(response.status, message, body?.detail?.code)
  }
  return response
}

export function createHttpService(): ExecutionService {
  let presentation: PresentationCatalog | undefined
  let session: LocalSession | undefined
  let opening: Promise<LocalSession> | undefined
  let sessionLost: (() => void) | undefined
  let active: string | undefined
  let pendingStart = false
  let viewGeneration = 0
  let activeView: object | undefined
  let revoking = false

  function forgetSession(token: string, notify = false) {
    if (session?.token !== token) return
    const onLost = sessionLost
    session = undefined
    active = undefined
    activeView = undefined
    pendingStart = false
    sessionLost = undefined
    if (notify) onLost?.()
  }

  async function authorizedRequest(path: string, token: string, init?: RequestInit) {
    try {
      return await request(path, init, token)
    } catch (error) {
      if (error instanceof ReviewApiError && error.status === 401) forgetSession(token, true)
      throw error
    }
  }

  async function openSession() {
    const started = Date.now()
    const response = await request("/api/session", { method: "POST", headers: { "X-CU04-Session": "new" } })
    const data: Session = await response.json()
    session = { token: data.token, expiresAt: started + 1000 * data.expiresIn }
    return session
  }

  async function getSession() {
    if (session && session.expiresAt > Date.now()) return session
    if (session) forgetSession(session.token, true)
    opening ??= openSession().finally(() => { opening = undefined })
    return opening
  }

  async function sessionRequest(path: string, init?: RequestInit) {
    const send = async () => authorizedRequest(path, (await getSession()).token, init)
    try {
      return await send()
    } catch (error) {
      if (!init?.method && error instanceof ReviewApiError && error.status === 401) return send()
      throw error
    }
  }

  async function close() {
    if (!session || (!active && !pendingStart)) return
    const { token } = session
    const execution = active
    ++viewGeneration
    revoking = true
    try {
      // Si se perdió el 202, revocar la sesión también elimina la ejecución sin identificador.
      await authorizedRequest(execution ?? "/api/session", token, { method: "DELETE" })
    } catch (error) {
      if (!(error instanceof ReviewApiError) || (error.status !== 401 && error.status !== 404)) throw error
    } finally {
      revoking = false
    }
    if (!execution) forgetSession(token)
    if (session?.token === token) {
      active = undefined
      activeView = undefined
      pendingStart = false
      sessionLost = undefined
    }
  }

  return {
    examples: [],
    settings: createHttpSettings(sessionRequest),
    catalog: () => presentation,
    async connect() {
      const response = await sessionRequest("/api/presentation?version=1.1")
      const preferred = response.headers.get("X-CU04-Presentation-Version") === "1.2"
        ? await sessionRequest("/api/presentation?version=1.2") : response
      const catalog: Presentation = await preferred.json()
      const text = catalog.schemaVersion === "1.1" || catalog.schemaVersion === "1.2" ? catalog.text : undefined
      const collection = catalog.schemaVersion === "1.2" ? catalog.collection ?? undefined : undefined
      if (collection && ![collection.maxNotes, collection.maxNoteCodePoints, collection.maxTotalCodePoints]
        .every(value => Number.isSafeInteger(value) && value > 0)) throw new Error("Límites de colección inválidos.")
      if ((catalog.version !== 1 && (!text || !Number.isSafeInteger(text.maxCodePoints) || text.maxCodePoints < 1 ||
        !Number.isSafeInteger(text.inferenceMaxCodePoints) || text.inferenceMaxCodePoints < 1)) ||
        catalog.incorporationEnabled !== false ||
        !Array.isArray(catalog.fieldIds)) {
        throw new Error("La configuración del servidor tiene un formato incompatible.")
      }
      presentation = {
        groups: catalog.catalog ?? demoCatalog.groups,
        exampleFieldIds: catalog.fieldIds,
        uploadFieldIds: catalog.uploadFieldIds ?? catalog.fieldIds, text, collection,
      }
      return catalog.examples
    },
    close,
    leave() {
      if (!session) return
      const { token } = session
      forgetSession(token)
      void request("/api/session", { method: "DELETE", keepalive: true }, token).catch(() => {})
    },
    async run(input, onProgress, onSessionLost, signal) {
      if (input.sources) {
        const { singlePatient, fieldIds, sources } = input
        const files = sources.flatMap(source => source.kind === "pdf" ? [source.file] : [])
        const notes = sources.flatMap(source => source.kind === "texto" ? [source.text] : [])
        if (notes.length === 0) input = { singlePatient, fieldIds, files }
        else if (notes.length === 1 && files.length === 0) input = { singlePatient, fieldIds, text: notes[0] }
        else if (!presentation?.collection) throw new Error("La colección no está habilitada.")
      }
      await close()
      const { token, expiresAt } = await getSession()
      signal?.throwIfAborted()
      const requestSignal = (milliseconds = 10_000) => {
        const timeout = AbortSignal.timeout(milliseconds)
        return signal ? AbortSignal.any([signal, timeout]) : timeout
      }
      try {
        pendingStart = true
        let endpoint = "/api/executions"
        let init: RequestInit
        const textInput = input.text !== undefined
        const collectionInput = input.sources !== undefined
        if (input.sources) {
          endpoint += "/sources"
          const form = new FormData()
          form.append("selection", JSON.stringify({ schemaVersion: "1.2", singlePatient: input.singlePatient, fieldIds: input.fieldIds }))
          for (const source of input.sources) {
            if (source.kind === "pdf") form.append("files", source.file)
            else form.append("text", JSON.stringify(source.text))
          }
          init = { method: "POST", body: form }
        } else if (textInput) {
          endpoint += "/text"
          init = { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...input, schemaVersion: "1.1" }) }
        } else if (input.files) {
          endpoint += "/uploads"
          const form = new FormData()
          form.append("selection", JSON.stringify({ singlePatient: input.singlePatient, fieldIds: input.fieldIds }))
          for (const file of input.files) form.append("files", file)
          init = { method: "POST", body: form }
        } else {
          init = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) }
        }
        const created = await authorizedRequest(endpoint, token, {
          ...init, signal: requestSignal(input.files || textInput || collectionInput ? 45_000 : 10_000),
        })
        const received: Status = await created.json()
        if (!/^[\w-]+$/.test(received.id)) throw new Error("La ejecución devuelta por el servidor no es válida.")
        const url = `/api/executions/${received.id}`
        active = url
        pendingStart = false
        let status = received
        while (status.state === "recibida" || status.state === "en_curso") {
          signal?.throwIfAborted()
          onProgress?.(status.stage ? (textInput && status.stage === "documental" ? "Preparando el texto pegado…" : stages[status.stage]) : status.state === "recibida" ?
            "Solicitud recibida…" : "Iniciando el recorrido…")
          await new Promise(resolve => setTimeout(resolve, 300))
          signal?.throwIfAborted()
          status = await (await authorizedRequest(url, token, { signal: requestSignal() })).json() as Status
        }
        if (status.state !== "completada" && status.state !== "completada_con_incidencias") {
          const issue = status.issue
          const stage = issue?.stage === "clinica" ? "clínica" : issue?.stage
          const detail = issue?.diagnosticId ? ` Diagnóstico ${issue.diagnosticId}.` : ""
          throw new Error(`${stage ? `Fase ${stage}. ` : ""}${issue?.message ?? "No se pudo completar el recorrido."}${detail}`)
        }
        const result: Result | TextResult | CollectionResult = await (await authorizedRequest(url + "/result", token, {
          signal: requestSignal(),
        })).json()
        const textResult = "modality" in result && result.modality === "texto_pegado" ? result : undefined
        const collectionResult = "modality" in result && result.modality === "coleccion" ? result : undefined
        const reviewVersion = collectionInput ? "1.2" : textResult?.schemaVersion === "1.3" ? "1.3" : textInput ? "1.1" : "1.0"
        const preparationVersions = {
          "1.0": ["1", "2.0"], "1.1": ["1.1", "2.1"], "1.2": ["1.2", "2.2"], "1.3": ["1.3", "2.3"],
        }[reviewVersion]
        if (collectionInput !== !!collectionResult || (collectionResult && collectionResult.schemaVersion !== "1.2") ||
          textInput !== !!textResult || (textResult && !["1.1", "1.3"].includes(textResult.schemaVersion))) {
          throw new Error("El resultado tiene una modalidad o versión incompatible.")
        }
        const reviewPath = url + "/review"
        const initial: ReviewSnapshot = await (await authorizedRequest(reviewPath, token, {
          signal: requestSignal(),
        })).json()
        signal?.throwIfAborted()
        if (session?.token !== token || active !== url || initial.executionId !== received.id ||
          initial.schemaVersion !== reviewVersion || initial.reviewedSet.schemaVersion !== reviewVersion ||
          !preparationVersions.includes(initial.reviewedSet.base.preparationVersion) ||
          initial.reviewedSet.executionId !== received.id ||
          initial.reviewedSet.reviewVersion !== initial.version || !Number.isSafeInteger(initial.version) || initial.version < 0) {
          throw new Error("No se pudo abrir la revisión de esta ejecución.")
        }
        sessionLost = onSessionLost
        const view = {}
        activeView = view
        const generation = () => {
          if (revoking || activeView !== view || session?.token !== token) return undefined
          if (session.expiresAt <= Date.now()) {
            forgetSession(token, true)
            return undefined
          }
          return viewGeneration
        }
        const revision = createRemoteReview(initial, (command?: ReviewCommand) => command ?
          request(reviewPath + "/commands", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(command),
          }, token) : request(reviewPath, {}, token),
        generation, () => forgetSession(token, true))

        async function sendResult<T>(path: string, signal: AbortSignal, read: (response: Response) => Promise<T>,
          body?: object, method = body ? "POST" : "GET"): Promise<T> {
          const started = generation()
          if (started === undefined) throw new Error("La ejecución ya no está disponible.")
          const response = await authorizedRequest(url + path, token, {
            method, signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
            ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
          })
          const value = await read(response)
          signal.throwIfAborted()
          if (generation() !== started) throw new Error("La ejecución ya no está disponible.")
          return value
        }

        const researchCsv: ResearchCsvExport = {
          preview: (expectedVersion, signal) =>
            sendResult("/research-csv/preview", signal, async response => {
              const preview = await response.json()
              if (preview?.version !== expectedVersion || typeof preview.csv !== "string" ||
                !/^[a-zA-Z0-9_-]{32}$/.test(preview.previewId)) {
                throw new Error("La vista previa no corresponde a la revisión seleccionada.")
              }
              return preview
            }, { expectedVersion }),
          download: (previewId, signal) => sendResult("/research-csv/download", signal, response => {
            if (response.headers.get("Content-Type")?.split(";")[0] !== "text/csv") {
              throw new Error("El servidor no devolvió un CSV de investigación.")
            }
            return response.blob()
          }, { previewId }),
        }

        if (collectionResult) {
          const seen = new Set<string>()
          const documents: ExecutionDocument[] = []
          const sources = collectionResult.sources.map((source, index) => {
            const { id, kind, label, order } = source
            if ((kind !== "pdf" && kind !== "texto") || seen.has(id) || order !== index + 1 || typeof label !== "string" ||
                !(kind === "pdf" ? /^D[1-8]$/ : /^T[1-4]$/).test(id)) {
              throw new Error("El manifiesto de fuentes no es válido.")
            }
            seen.add(id)
            const path = kind === "pdf" ? "/documents/" + id : "/text-blocks/" + id
            if (source.url !== url + path && !(kind === "pdf" && source.url === null)) {
              throw new Error("La referencia al original no es válida.")
            }
            if (kind === "pdf" && source.url) documents.push({
              id, filename: label, pdfUrl: source.url, authorization: `Bearer ${token}`,
              onUnauthorized: () => { if (activeView === view && !revoking) forgetSession(token, true) },
            })
            return { id, kind, label, available: source.url !== null, textBlock: kind === "texto" ? {
              id,
              read: (signal: AbortSignal) => sendResult(path, signal, async response => {
                const original = await response.json()
                if (original.schemaVersion !== "1.2" || original.blockId !== id ||
                    original.order !== order || typeof original.text !== "string") {
                  throw new Error("El texto original devuelto no corresponde a la fuente solicitada.")
                }
                return original.text as string
              }),
            } : undefined }
          })
          return { revision, researchCsv, fields: collectionResult.fields, issues: collectionResult.issues, expiresAt, documents, sources }
        }

        if (textResult) {
          const block = textResult.textBlocks?.[0]
          const path = "/text-blocks/T1"
          if (textResult.textBlocks?.length !== 1 || block?.blockId !== "T1" ||
            block?.order !== 1 || block?.textUrl !== url + path) {
            throw new Error("La referencia al texto original no es válida.")
          }
          return {
            revision, researchCsv, fields: textResult.fields, issues: textResult.issues, expiresAt, documents: [],
            textBlock: {
              id: block.blockId,
              read: signal => sendResult(path, signal, async response => {
                const original = await response.json()
                if (original.schemaVersion !== "1.1" || original.blockId !== block.blockId ||
                  original.order !== block.order || typeof original.text !== "string") {
                  throw new Error("El texto original devuelto no corresponde al bloque solicitado.")
                }
                return original.text
              }),
            },
          }
        }
        if (!("documents" in result)) throw new Error("Los documentos PDF no están disponibles.")

        const csvExport: CsvExport = {
          status: signal => sendResult("/csv", signal, response => response.json()),
          preview: (input, signal) => sendResult("/csv/preview", signal, response => response.json(), input),
          download: (previewId, signal) => sendResult("/csv/download", signal, response => {
            if (response.headers.get("X-CU04-CSV-Status") !== "pendiente_importacion_manual" ||
              response.headers.get("Content-Type")?.split(";")[0] !== "text/csv") {
              throw new Error("El servidor no devolvió un CSV confirmado.")
            }
            return response.blob()
          }, { previewId }),
        }

        const operationsPath = (id: string) => "/redcap/operations/" + encodeURIComponent(id)
        const redcapUpdate: RedcapUpdate = {
          status: signal => sendResult("/redcap", signal, async response => {
            const status = await response.json()
            if (typeof status?.available !== "boolean" || !Array.isArray(status.contextFields) ||
              !Array.isArray(status.operations) || !Number.isSafeInteger(status.version) ||
              typeof status.updateAvailable !== "boolean" ||
              (status.creation !== null && (!["explicit", "auto"].includes(status.creation?.idStrategy) ||
                (status.creation.event !== null && typeof status.creation.event !== "string")))) {
              throw new Error("La disponibilidad REDCap devuelta por el servidor no es válida.")
            }
            return status
          }),
          preview: (input, signal) => sendResult("/redcap/preview", signal, response => response.json(), input),
          operation: (id, signal) => sendResult(operationsPath(id), signal, response => response.json()),
          confirm: (id, version, conflicts, signal) =>
            sendResult(operationsPath(id) + "/confirm", signal, response => response.json(), { version, conflicts }),
          reconcile: (id, signal) =>
            sendResult(operationsPath(id) + "/reconcile", signal, response => response.json(), undefined, "POST"),
        }

        return {
          revision, researchCsv, csvExport, redcapUpdate,
          fields: result.fields, issues: result.issues, expiresAt,
          documents: result.documents.map(document => ({
            ...document, authorization: `Bearer ${token}`,
            onUnauthorized: () => {
              if (activeView === view && !revoking) forgetSession(token, true)
            },
          })),
        }
      } catch (error) {
        if (error instanceof ReviewApiError) pendingStart = false
        if (signal?.aborted) await close()
        else await close().catch(() => {}) // Un fallo de limpieza conserva la referencia para el siguiente intento.
        signal?.throwIfAborted()
        throw error
      }
    },
  }
}
