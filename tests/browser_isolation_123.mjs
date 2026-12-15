// Regresión Playwright de aislamiento en la misma pestaña, cierre incierto y respuestas tardías (#123).
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"

const require = createRequire(import.meta.url)
const { firefox, chromium } = require(process.env.CU04_PLAYWRIGHT_MODULE ?? "playwright-core")

const mode = process.argv[2]
const manifestPath = process.argv[3]
assert.ok((mode === "assisted" || mode === "strict") && manifestPath, "Uso: node tests/browser_isolation_123.mjs <assisted|strict> <manifest.json>")
const fixture = JSON.parse(readFileSync(manifestPath, "utf8"))
const app = fixture.url

const engines = [
  ...(process.env.CU04_FIREFOX ? [["Firefox", firefox, process.env.CU04_FIREFOX]] : []),
  ...(process.env.CU04_CHROMIUM ? [["Chromium", chromium, process.env.CU04_CHROMIUM]] : []),
]
assert.ok(engines.length, "Configura CU04_FIREFOX o CU04_CHROMIUM con un navegador instalado")

function deferred() {
  let resolve
  const promise = new Promise(r => { resolve = r })
  return { promise, resolve }
}

async function selectOnly367(page) {
  const selectAll = page.getByRole("checkbox", { name: "Seleccionar todos los campos disponibles" })
  if (await selectAll.isChecked()) await selectAll.uncheck()
  const group = page.getByText("Tratamiento del Tumor", { exact: true })
  const field367 = page.getByRole("checkbox", { name: /367/ })
  if (!await field367.isVisible()) await group.click()
  if (!await field367.isChecked()) await field367.check()
}

async function addCollectionSources(page, pdfPath, noteText) {
  const editor = page.getByRole("textbox", { name: "Texto pegado" })
  await editor.waitFor()
  await page.locator('input[type="file"]').setInputFiles(pdfPath)
  await page.getByRole("list", { name: "Fuentes documentales" }).getByText(fixture.filename).waitFor()
  await editor.fill(noteText)
  await page.getByRole("button", { name: "Añadir texto", exact: true }).click()
  await page.getByRole("status").filter({ hasText: "Texto añadido" }).waitFor()
  await selectOnly367(page)
  const patient = page.getByRole("checkbox", { name: /único paciente/ })
  if (!await patient.isChecked()) await patient.check()
}

async function waitForResultAndLocation(page, endpoint) {
  const created = page.waitForResponse(res => new URL(res.url()).pathname === endpoint && res.request().method() === "POST")
  const resultRes = page.waitForResponse(res => new URL(res.url()).pathname.endsWith("/result") && res.request().method() === "GET")
  await page.getByRole("button", { name: "Iniciar extracción" }).click()
  const [started, res] = await Promise.all([created, resultRes])
  assert.equal(started.status(), 202)
  assert.equal(res.status(), 200)
  return { runPath: await started.headerValue("location"), result: await res.json() }
}

async function verifyAssistedSameTab(engineName, browser) {
  const page = await browser.newPage()
  const foreignContext = await browser.newContext()
  const foreignPage = await foreignContext.newPage()
  try {
    // Abrir sesión en la pestaña principal y una segunda sesión en un contexto separado.
    const sessionA = page.waitForResponse(res => new URL(res.url()).pathname === "/api/session" && res.request().method() === "POST")
    await page.goto(app)
    const tokenA = (await (await sessionA).json()).token
    const authA = "Bearer " + tokenA

    const sessionForeign = foreignPage.waitForResponse(res => new URL(res.url()).pathname === "/api/session" && res.request().method() === "POST")
    await foreignPage.goto(app)
    const tokenForeign = (await (await sessionForeign).json()).token
    const authForeign = "Bearer " + tokenForeign
    assert.notEqual(tokenA, tokenForeign)

    // --- Ejecución A: colección D1 + T1 (CANARIO-BROWSER-A, 11/01/2024) ---
    await addCollectionSources(page, fixture.pdfA, fixture.noteA)
    const { runPath: runA, result: resultA } = await waitForResultAndLocation(page, "/api/executions/sources")
    const suggestions = page.getByRole("region", { name: "Sugerencias para revisión" })
    await suggestions.getByText("11/01/2024", { exact: true }).waitFor()

    // Sesión ajena en otro contexto: 404 en resultado, revisión y originales; 409 al intentar competir.
    for (const suffix of ["/result", "/review", "/documents/D1", "/text-blocks/T1"]) {
      const denied = await foreignPage.evaluate(async ([target, auth]) => {
        const res = await fetch(target, { headers: { Authorization: auth } })
        return res.status
      }, [app + runA + suffix, authForeign])
      assert.equal(denied, 404, `La sesión ajena no debe acceder a ${suffix}`)
    }
    const busy = await foreignPage.evaluate(async ([target, auth]) => {
      const res = await fetch(target, {
        method: "POST",
        headers: { Authorization: auth, "Content-Type": "application/json" },
        body: JSON.stringify({ schemaVersion: "1.1", text: "competidor", singlePatient: true, fieldIds: ["fecha_ultimo_seguimiento_l"] }),
      })
      return res.status
    }, [app + "/api/executions/text", authForeign])
    assert.equal(busy, 409, "Una segunda sesión debe recibir 409 mientras A está activa")

    // Comprobar contexto textual de A (sin <mark>) y contexto PDF de A (con caja digitalBox).
    await suggestions.getByRole("button", { name: /Abrir contexto de texto/ }).press("Enter")
    const originalA = page.getByRole("region", { name: "Texto original" })
    await originalA.locator("pre").waitFor()
    assert.equal(await originalA.locator("pre").textContent(), fixture.noteA)
    assert.equal(await originalA.locator("mark").count(), 0)

    await suggestions.getByRole("button", { name: /Abrir contexto PDF/ }).press("Enter")
    const pdfViewer = page.getByRole("region", { name: "Visor PDF" })
    await pdfViewer.locator("canvas").waitFor()
    await pdfViewer.locator(".result-viewer-highlight").waitFor()
    assert.equal(await pdfViewer.locator(".result-viewer-highlight").count(), 1)
    assert.ok((await pdfViewer.textContent()).includes("CANARIO-BROWSER-A"))

    // Confirmar sugerencia 1 en A -> versión 1.
    await suggestions.getByRole("button", { name: "Confirmar sugerencia 1" }).click()
    await suggestions.getByText("Sugerencia confirmada", { exact: true }).waitFor()
    await page.getByText("Versión de revisión 1").waitFor()

    // --- Cierre incierto desde resultados (pérdida antes de llegar al servidor) ---
    let failedOnce = false
    await page.route(app + runA, async route => {
      if (route.request().method() === "DELETE" && !failedOnce) {
        failedOnce = true
        await route.abort("failed")
        return
      }
      await route.continue()
    })
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    await page.getByRole("button", { name: "Descartar y cerrar" }).click()
    await page.getByRole("alert").filter({ hasText: "No se pudo confirmar el cierre" }).waitFor()

    // Mientras es incierto: original, decisiones y resumen clínico fuera del DOM.
    assert.equal(await page.getByRole("region", { name: "Texto original" }).count(), 0)
    assert.equal(await page.getByRole("region", { name: "Visor PDF" }).count(), 0)
    assert.equal(await page.getByRole("region", { name: "Variables extraídas" }).count(), 0)
    assert.equal(await page.getByText("Sugerencia confirmada").count(), 0)
    assert.ok(!(await page.locator("body").innerText()).includes("CANARIO-BROWSER-A"))
    // Acciones de recuperación disponibles: al actualizar reconstruye A (v1).
    await page.getByRole("button", { name: "Actualizar revisión" }).click()
    await suggestions.getByText("Sugerencia confirmada", { exact: true }).waitFor()
    await page.getByText("Versión de revisión 1").waitFor()
    await page.unroute(app + runA)

    // --- Retener una lectura T1 de A, cerrar A y abrir B en LA MISMA PESTAÑA ---
    const releaseTextA = deferred()
    const textARequested = deferred()
    let heldTextA = false
    await page.route(app + runA + "/text-blocks/T1", async route => {
      if (!heldTextA) {
        heldTextA = true
        const real = await route.fetch()
        const body = await real.body()
        const headers = real.headers()
        textARequested.resolve()
        await releaseTextA.promise
        await route.fulfill({ status: 200, headers, body })
        return
      }
      await route.continue()
    })
    await suggestions.getByRole("button", { name: /Abrir contexto de texto/ }).click()
    await textARequested.promise

    // Cerrar A realmente (204) mientras la lectura T1 de A está retenida.
    const deleteA = page.waitForResponse(res => new URL(res.url()).pathname === runA && res.request().method() === "DELETE")
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    await page.getByRole("button", { name: "Descartar y cerrar" }).click()
    assert.equal((await deleteA).status(), 204)
    await page.getByRole("heading", { name: "Nueva extracción" }).waitFor()

    // Abrir B en la misma pestaña reutilizando filename "mismo.pdf", D1, T1 y variable 367.
    await addCollectionSources(page, fixture.pdfB, fixture.noteB)
    const { runPath: runB } = await waitForResultAndLocation(page, "/api/executions/sources")
    assert.notEqual(runA, runB)
    await suggestions.getByText("22/02/2025", { exact: true }).waitFor()
    await page.getByText("Versión de revisión 0").waitFor()
    assert.equal(await page.getByText("Sugerencia confirmada").count(), 0)

    // Abrir T1 de B, verificar contenido exacto y liberar ahora la respuesta tardía T1 de A.
    await suggestions.getByRole("button", { name: /Abrir contexto de texto/ }).press("Enter")
    const originalB = page.getByRole("region", { name: "Texto original" })
    await originalB.locator("pre").waitFor()
    assert.equal(await originalB.locator("pre").textContent(), fixture.noteB)
    assert.equal(await originalB.locator("mark").count(), 0)

    releaseTextA.resolve()
    await page.waitForTimeout(150)
    assert.equal(await originalB.locator("pre").textContent(), fixture.noteB)
    assert.ok(!(await page.locator("body").innerText()).includes("CANARIO-BROWSER-A"))

    // --- Secuencia PDF -> texto -> mismo PDF (D1 -> T1 -> D1) reteniendo la primera carga de D1 ---
    const releaseFirstPdfB = deferred()
    const firstPdfBRequested = deferred()
    let pdfBRequests = 0
    await page.route(app + runB + "/documents/D1", async route => {
      pdfBRequests += 1
      if (pdfBRequests === 1) {
        const real = await route.fetch()
        const body = await real.body()
        const headers = real.headers()
        firstPdfBRequested.resolve()
        await releaseFirstPdfB.promise
        await route.fulfill({ status: 200, headers, body })
        return
      }
      await route.continue()
    })
    const selector = page.getByRole("combobox", { name: "Fuente documental" })
    await selector.selectOption("D1")
    await firstPdfBRequested.promise
    await selector.selectOption("T1")
    await originalB.locator("pre").waitFor()
    await selector.selectOption("D1")
    await pdfViewer.locator("canvas").waitFor()
    await pdfViewer.getByText("CANARIO-BROWSER-B").waitFor()
    releaseFirstPdfB.resolve()
    await page.waitForTimeout(150)
    assert.ok((await pdfViewer.textContent()).includes("CANARIO-BROWSER-B"))
    assert.ok(!(await page.locator("body").innerText()).includes("CANARIO-BROWSER-A"))
    assert.equal(await page.evaluate(() => window.getSelection()?.toString() ?? ""), "")
    await page.unroute(app + runB + "/documents/D1")
    await page.unroute(app + runA + "/text-blocks/T1")

    // --- Retener bytes PDF D1 de B, cerrar B y abrir C (solo PDF) con respuesta tardía de B ---
    const releasePdfB = deferred()
    const pdfBHeld = deferred()
    let heldPdfB = false
    await page.route(app + runB + "/documents/D1", async route => {
      if (!heldPdfB) {
        heldPdfB = true
        const real = await route.fetch()
        const body = await real.body()
        const headers = real.headers()
        pdfBHeld.resolve()
        await releasePdfB.promise
        await route.fulfill({ status: 200, headers, body })
        return
      }
      await route.continue()
    })
    await selector.selectOption("T1")
    await originalB.locator("pre").waitFor()
    await selector.selectOption("D1")
    await pdfBHeld.promise

    // Verificar bloqueo de destinos CSV/REDCap en B antes de cerrar.
    for (const dest of ["/csv/preview", "/redcap/preview"]) {
      const status = await page.evaluate(async ([target, auth]) => {
        const res = await fetch(target, { method: "POST", headers: { Authorization: auth } })
        return [res.status, (await res.json()).detail.code]
      }, [app + runB + dest, authA])
      assert.deepEqual(status, [409, "text_review_only"])
    }

    const deleteB = page.waitForResponse(res => new URL(res.url()).pathname === runB && res.request().method() === "DELETE")
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    assert.equal((await deleteB).status(), 204)
    await page.getByRole("heading", { name: "Nueva extracción" }).waitFor()

    // Abrir C (solo PDF A en misma pestaña) y liberar los bytes retenidos de B después de que C sea visible.
    await page.locator('input[type="file"]').setInputFiles(fixture.pdfA)
    await page.getByRole("list", { name: "Fuentes documentales" }).getByText(fixture.filename).waitFor()
    await selectOnly367(page)
    await page.getByRole("checkbox", { name: /único paciente/ }).check()
    const { runPath: runC } = await waitForResultAndLocation(page, "/api/executions/uploads")
    await pdfViewer.locator("canvas").waitFor()
    await pdfViewer.getByText("CANARIO-BROWSER-A").waitFor()
    releasePdfB.resolve()
    await page.waitForTimeout(150)
    assert.ok((await pdfViewer.textContent()).includes("CANARIO-BROWSER-A"))
    assert.ok(!(await pdfViewer.textContent()).includes("CANARIO-BROWSER-B"))
    await page.unroute(app + runB + "/documents/D1")

    const deleteC = page.waitForResponse(res => new URL(res.url()).pathname === runC && res.request().method() === "DELETE")
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    assert.equal((await deleteC).status(), 204)
    await page.getByRole("heading", { name: "Nueva extracción" }).waitFor()

    console.log(`${engineName} ${browser.version()} (assisted): aislamiento misma pestaña, 2ª sesión, cierre incierto, T1/D1 tardíos y D1->T1->D1 OK`)
  } finally {
    await foreignContext.close()
    await page.close()
  }
}

async function verifyStrictSameTab(engineName, browser) {
  const page = await browser.newPage()
  try {
    await page.goto(app)
    // --- Ejecución A: texto estricto con intervalo Unicode + cierre incierto tras 204 ---
    await page.getByRole("button", { name: "Pegar texto" }).click()
    await page.getByRole("textbox", { name: "Texto pegado" }).fill(fixture.strictTextA)
    await selectOnly367(page)
    await page.getByRole("checkbox", { name: /único paciente/ }).check()
    const { runPath: runA } = await waitForResultAndLocation(page, "/api/executions/text")

    const citation = page.getByRole("button", { name: /Abrir evidencia.*Bloque T1/i })
    await citation.press("Enter")
    assert.equal(await page.locator("mark").textContent(), fixture.strictQuoteA)
    assert.equal(await page.getByRole("region", { name: "Texto original" }).locator("pre").textContent(), fixture.strictTextA)

    await page.getByRole("button", { name: "Aceptar", exact: true }).click()
    await page.getByText("1 de 1 variables revisadas").waitFor()
    await page.getByText("Versión de revisión 1").waitFor()

    // Interceptar DELETE: reenviar al servidor (204 real), pero cortar la respuesta al navegador.
    await page.route(app + runA, async route => {
      if (route.request().method() === "DELETE") {
        const real = await route.fetch()
        assert.equal(real.status(), 204)
        await route.abort("failed")
        return
      }
      await route.continue()
    })
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    await page.getByRole("button", { name: "Descartar y cerrar" }).click()
    await page.getByRole("alert").filter({ hasText: "No se pudo confirmar el cierre" }).waitFor()
    assert.equal(await page.getByRole("region", { name: "Texto original" }).count(), 0)
    assert.equal(await page.getByRole("region", { name: "Variables extraídas" }).count(), 0)
    assert.ok(!(await page.locator("body").innerText()).includes("CANARIO-STRICT-A"))
    await page.unroute(app + runA)

    // Actualizar revisión recibe 404 porque el servidor ya cerró A -> vuelve al formulario.
    await page.getByRole("button", { name: "Actualizar revisión" }).click()
    await page.getByRole("heading", { name: "Nueva extracción" }).waitFor()

    // --- Ejecución B en la misma pestaña: texto -> PDF ---
    await page.locator('input[type="file"]').setInputFiles(fixture.pdfB)
    await page.getByRole("list", { name: "PDF seleccionados" }).getByText(fixture.filename).waitFor()
    await selectOnly367(page)
    await page.getByRole("checkbox", { name: /único paciente/ }).check()
    const { runPath: runB } = await waitForResultAndLocation(page, "/api/executions/uploads")
    assert.notEqual(runA, runB)
    const pdfViewer = page.getByRole("region", { name: "Visor PDF" })
    await pdfViewer.locator("canvas").waitFor()
    await pdfViewer.getByText("CANARIO-PDF-STRICT-B").waitFor()
    await page.getByText("Versión de revisión 0").waitFor()
    await page.getByText("0 de 1 variables revisadas").waitFor()
    assert.ok(!(await page.locator("body").innerText()).includes("CANARIO-STRICT-A"))

    const deleteB = page.waitForResponse(res => new URL(res.url()).pathname === runB && res.request().method() === "DELETE")
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    assert.equal((await deleteB).status(), 204)
    await page.getByRole("heading", { name: "Nueva extracción" }).waitFor()

    console.log(`${engineName} ${browser.version()} (strict): resaltado Unicode, cierre incierto tras 204 y texto -> PDF en misma pestaña OK`)
  } finally {
    await page.close()
  }
}

for (const [name, engine, executablePath] of engines) {
  const browser = await engine.launch({ executablePath })
  try {
    if (mode === "assisted") await verifyAssistedSameTab(name, browser)
    else await verifyStrictSameTab(name, browser)
  } finally {
    await browser.close()
  }
}
