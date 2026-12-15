import { afterEach, expect, test, vi } from "vitest"
import examples from "../../../docs/fixtures/revision-http-examples.json"
import { createHttpService } from "./http-service"
import { revisionCase } from "./revision-test-fixtures"

afterEach(() => vi.unstubAllGlobals())

test("mantiene separado el resultado automático y aplica la secuencia versionada del contrato", async () => {
  const cases = examples.exchange.filter(item => !["deletedOrForeign", "expired"].includes(item.case))
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === "/api/session") return Response.json({ token: "sintetico", expiresIn: 1800 })
    if (path === "/api/executions") return Response.json({ id: "run-sintetico", state: "completada" })
    const next = cases.shift()
    expect(path).toBe(next?.path)
    expect(init?.method ?? "GET").toBe(next?.method)
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer sintetico")
    expect(init?.body ? JSON.parse(String(init.body)) : null).toEqual(next?.request)
    return Response.json(next?.response, { status: next?.status })
  })
  vi.stubGlobal("fetch", fetcher)
  const result = await createHttpService().run({ exampleId: "sintetico", singlePatient: true, fieldIds: ["material_presente", "usos_material", "fecha_hito"] })
  expect(result.revision?.initial.version).toBe(0)
  const review = result.revision!
  const accepted = await review.submit({ kind: "accept", fieldId: "usos_material", expectedVersion: 0 })
  expect(accepted.review?.reviewedSet.assignments[0]).toMatchObject({
    options: [{ optionCode: "2", value: 1 }, { optionCode: "6", value: 0 }],
  })
  expect(accepted.review?.decisions[0].value).toMatchObject({ options: { "8": "sin_determinar" } })
  expect(await review.submit({
    kind: "correct", fieldId: "fecha_hito", expectedVersion: 1, value: { kind: "date_dmy", value: "31/02/2000" },
  })).toMatchObject({ error: "Introduce una fecha de calendario válida." })
  expect(await review.submit({ kind: "undo", fieldId: "usos_material", expectedVersion: 0 }))
    .toMatchObject({ review: { version: 1 }, error: expect.stringContaining("ha cambiado") })
  const correction = { kind: "correct", fieldId: "material_presente", value: { kind: "code", value: "0" } } as const
  expect(await review.submit({ ...correction, expectedVersion: 1 })).toMatchObject({
    changed: true, review: { version: 2, fields: [expect.anything(), { invalidation: { causedByFieldId: "material_presente" } }, expect.anything()] },
  })
  expect(await review.submit({ ...correction, expectedVersion: 2 })).toMatchObject({ changed: false, review: { version: 2 } })
  expect(result.fields[0].value).toBe(1)
  expect(cases).toHaveLength(0)
})

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(complete => { resolve = complete })
  return { promise, resolve }
}

function reviewTransport(handle: (path: string, method: string) => Promise<Response> | Response) {
  let opened = 0
  let runs = 0
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    if (path === "/api/session" && method === "POST") return Response.json({ token: `session-${++opened}`, expiresIn: 1800 })
    if (path === "/api/executions") return Response.json({ id: ++runs === 1 ? "run-sintetico" : "run-nuevo", state: "completada" })
    if (method === "DELETE") return new Response(null, { status: 204 })
    if (path.endsWith("/result")) return Response.json(revisionCase("result").response)
    return handle(path, method)
  })
  vi.stubGlobal("fetch", fetcher)
  const service = createHttpService()
  const run = (onLost?: () => void) => service.run({ exampleId: "sintetico", singlePatient: true,
    fieldIds: ["material_presente", "usos_material", "fecha_hito"] }, undefined, onLost)
  return { service, run, fetcher }
}

const accept = { kind: "accept", fieldId: "usos_material", expectedVersion: 0 } as const
const snapshot = () => revisionCase("initial").response

test("serializa envíos, descarta una respuesta tardía tras el cierre y aísla la ejecución nueva", async () => {
  const post = deferred<Response>()
  const { service, run, fetcher } = reviewTransport((path, method) => {
    if (method === "POST") return post.promise
    const initial = snapshot()
    const executionId = path.includes("run-nuevo") ? "run-nuevo" : initial.executionId
    return Response.json({ ...initial, executionId, reviewedSet: { ...initial.reviewedSet, executionId } })
  })
  const firstResult = await run()
  const first = firstResult.revision!
  const old = first.submit(accept)
  await expect(first.submit(accept)).resolves.toMatchObject({ error: expect.stringContaining("en curso") })
  await service.close!()
  const newSessionLost = vi.fn()
  const second = (await run(newSessionLost)).revision!
  firstResult.documents[0].onUnauthorized?.()
  expect(newSessionLost).not.toHaveBeenCalled()
  await expect(second.refresh()).resolves.toMatchObject({ review: { executionId: "run-nuevo" } })
  post.resolve(Response.json(revisionCase("invalidateDependent").response))
  expect((await old).review).toBeUndefined()
  expect((await first.refresh()).review).toBeUndefined()
  expect(second.initial).toMatchObject({ version: 0, executionId: "run-nuevo", decisions: [] })
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(1)
})

test("resincroniza una mutación incierta y bloquea otros comandos si el GET falla", async () => {
  let gets = 0
  let posts = 0
  const { run } = reviewTransport((_path, method) => {
    if (method === "POST") {
      ++posts
      throw new Error("Conexión perdida")
    }
    if (++gets === 1) return Response.json(snapshot())
    if (gets === 2) throw new Error("Conexión perdida")
    return Response.json(revisionCase("resync").response)
  })
  const review = (await run()).revision!
  await expect(review.submit(accept)).resolves.toMatchObject({ blocked: true })
  await expect(review.submit(accept)).resolves.toMatchObject({ blocked: true })
  expect(posts).toBe(1)
  await expect(review.refresh()).resolves.toMatchObject({ review: { version: 1 }, changed: false })
  expect(gets).toBe(3)
})

test.each(["expired", "deletedOrForeign"] as const)("descarta el resultado ante %s sin reenviar ni abrir sesión", async name => {
  const onLost = vi.fn()
  const { run, fetcher } = reviewTransport((_path, method) => {
    const failure = revisionCase(name)
    return method === "POST" ? Response.json(failure.response, { status: failure.status }) : Response.json(snapshot())
  })
  const review = (await run(onLost)).revision!
  await expect(review.submit(accept)).resolves.toMatchObject({ discard: true })
  expect(onLost).toHaveBeenCalledTimes(name === "expired" ? 1 : 0)
  expect(fetcher.mock.calls.filter(([url]) => url === "/api/session")).toHaveLength(1)
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/commands"))).toHaveLength(1)
})
