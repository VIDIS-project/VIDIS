import { afterEach, expect, test, vi } from "vitest"
import { loadPdf } from "./pdf-engine"

afterEach(() => vi.unstubAllGlobals())

test("notifica una sesión rechazada antes de cargar el PDF", async () => {
  const unauthorized = vi.fn()
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 401 })))
  const task = loadPdf("/api/executions/abc/documents/D1", "Bearer caducado", unauthorized)
  await expect(task.promise).rejects.toThrow("PDF no disponible")
  expect(unauthorized).toHaveBeenCalledOnce()
  await task.destroy()
})
