// Regresión real contra el frontend compilado y el servidor sintético.
import assert from "node:assert/strict"
import { createServer } from "node:http"
import { once } from "node:events"
import { createRequire } from "node:module"

const require = createRequire(import.meta.url)
const { firefox, chromium } = require(process.env.CU04_PLAYWRIGHT_MODULE ?? "playwright-core")
const app = process.env.CU04_BROWSER_URL ?? "http://127.0.0.1:5173"
assert.ok(["http://127.0.0.1:5173", "http://127.0.0.1:8000"].includes(app))
const withText = process.argv.includes("--text")
const quote = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024"
const syntheticText = "😀\n" + quote
const syntheticSuggestion = "😀e\u0301\n" + quote
const fixture = "tests/fixtures/onco_digital_consulta.pdf"
const otherSite = createServer((_request, response) => {
  response.writeHead(200, { "Content-Type": "text/html" })
  response.end("<!doctype html><title>Origen sintético no autorizado</title>")
})

async function verifyMutation(response, status) {
  assert.equal(response.status(), status, response.url())
  const headers = await response.request().allHeaders()
  assert.equal(headers.origin, app)
  assert.equal(headers.referer, undefined)
  assert.equal(headers.cookie, undefined)
  assert.equal(headers["sec-fetch-mode"], "cors")
  assert.equal(await response.headerValue("referrer-policy"), "no-referrer")
  assert.equal(await response.headerValue("access-control-allow-origin"), null)
}

function responseFor(page, path, method) {
  return page.waitForResponse(response => new URL(response.url()).pathname === path &&
    response.request().method() === method)
}

async function verifyForeign(browser, url) {
  const page = await browser.newPage()
  try {
    await page.goto(url)
    assert.equal(await page.evaluate(async target => {
      try {
        await fetch(target + "/api/session", { method: "POST", headers: { "X-CU04-Session": "new" } })
        return "accessible"
      } catch {
        return "blocked"
      }
    }, app), "blocked")
    for (const origin of [url, "null"]) {
      const session = await fetch(app + "/api/session", {
        method: "POST", headers: { Origin: origin, "X-CU04-Session": "new" },
      })
      assert.equal(session.status, 403)
      assert.equal(session.headers.get("access-control-allow-origin"), null)
      assert.equal((await session.json()).detail.code, "forbidden_origin")
      const preflight = await fetch(app + "/api/session", {
        method: "OPTIONS", headers: {
          Origin: origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-cu04-session",
        },
      })
      assert.equal(preflight.status, 403)
      assert.equal(preflight.headers.get("access-control-allow-origin"), null)
    }
  } finally { await page.close() }
}

async function verifyFlow(browser, text, suggestion = false) {
  const page = await browser.newPage()
  let authorization
  try {
    const session = responseFor(page, "/api/session", "POST")
    const index = await page.goto(app)
    assert.equal(await index.headerValue("referrer-policy"), "no-referrer")
    const opened = await session
    await verifyMutation(opened, 201)
    authorization = "Bearer " + (await opened.json()).token
    if (text) {
      await page.getByRole("button", { name: "Pegar texto" }).click()
      await page.getByRole("textbox", { name: "Texto pegado" }).fill(suggestion ? syntheticSuggestion : syntheticText)
    } else {
      await page.locator('input[type="file"]').setInputFiles(fixture)
      await page.getByRole("list", { name: "PDF seleccionados" }).waitFor()
    }
    const all = page.getByRole("checkbox", { name: "Seleccionar todos los campos disponibles" })
    if (await all.isChecked()) await all.uncheck()
    await page.getByText("Tratamiento del Tumor", { exact: true }).click()
    await page.getByRole("checkbox", { name: /367/ }).check()
    await page.getByRole("checkbox", { name: /único paciente/ }).check()
    const admision = responseFor(page, text ? "/api/executions/text" : "/api/executions/uploads", "POST")
    const original = page.waitForResponse(response => response.request().method() === "GET" &&
      /\/api\/executions\/[^/]+\/(documents\/D1|text-blocks\/T1)$/.test(new URL(response.url()).pathname))
    await page.getByRole("button", { name: "Iniciar extracción" }).click()
    const [started, source] = await Promise.all([
      admision.then(async response => {
        await verifyMutation(response, 202)
        return response
      }),
      original,
    ])
    const run = await started.headerValue("location")
    assert.equal(source.status(), 200)
    assert.equal(await source.headerValue("cache-control"), "no-store")
    assert.ok((await source.request().allHeaders()).authorization === authorization)
    if (text) {
      const citation = suggestion
        ? page.getByRole("region", { name: "Sugerencias para revisión" })
          .getByRole("button", { name: "Abrir texto", exact: true })
        : page.getByRole("button", { name: /Abrir evidencia.*Bloque T1/i })
      await citation.press("Enter")
      assert.equal(await page.locator("mark").textContent(), quote)
      assert.equal(await page.getByRole("region", { name: "Texto original" }).locator("pre").textContent(),
        suggestion ? syntheticSuggestion : syntheticText)
    } else {
      await page.getByRole("region", { name: "Visor PDF" }).locator("canvas").waitFor()
    }
    const decision = responseFor(page, run + "/review/commands", "POST")
    const action = suggestion ? "Confirmar sugerencia 1" : text ? "Aceptar" : "Confirmar vacío"
    await page.getByRole("button", { name: action, exact: true }).click()
    await verifyMutation(await decision, 200)
    await page.getByText("1 de 1 variables revisadas").waitFor()
    if (suggestion) {
      await page.getByText("Sugerencia confirmada", { exact: true }).waitFor()
      for (const path of ["/csv/preview", "/redcap/preview"]) {
        const blocked = await fetch(app + run + path, { method: "POST",
          headers: { Origin: app, Authorization: authorization } })
        assert.equal(blocked.status, 409)
        assert.equal((await blocked.json()).detail.code, "text_review_only")
      }
    }
    const closed = responseFor(page, run, "DELETE")
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    await page.getByRole("button", { name: "Descartar y cerrar" }).click()
    await verifyMutation(await closed, 204)
    await page.getByRole("heading", { name: "Nueva extracción" }).waitFor()
    assert.equal((await fetch(source.url(), { headers: { Authorization: authorization } })).status, 404)
    const left = responseFor(page, "/api/session", "DELETE")
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide")))
    await verifyMutation(await left, 204)
    assert.equal((await fetch(app + "/api/presentation", { headers: { Authorization: authorization } })).status, 401)
    authorization = undefined
  } finally {
    try {
      if (authorization) {
        await fetch(app + "/api/session", { method: "DELETE", headers: { Origin: app, Authorization: authorization } })
      }
    } finally { await page.close() }
  }
}

otherSite.listen(0, "127.0.0.1")
await once(otherSite, "listening")
try {
  for (const [name, engine, executablePath] of [
    ["Firefox", firefox, process.env.CU04_FIREFOX],
    ["Chromium", chromium, process.env.CU04_CHROMIUM],
  ]) {
    const browser = await engine.launch({ executablePath })
    try {
      await verifyFlow(browser, false)
      if (withText) {
        await verifyFlow(browser, true)
        await verifyFlow(browser, true, true)
      }
      await verifyForeign(browser, "http://127.0.0.1:" + otherSite.address().port)
      console.log(`${name} ${browser.version()}: sesión, PDF${withText ? ", texto y sugerencia textual" : ""}, revisión, cierre y origen verificados`)
    } finally { await browser.close() }
  }
} finally { otherSite.close() }
