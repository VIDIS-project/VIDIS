// Ejecutar contra just demo-coleccion, con las rutas del PDF y la nota impresas por la demo.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"

const require = createRequire(import.meta.url)
const { firefox, chromium } = require(process.env.CU04_PLAYWRIGHT_MODULE ?? "playwright-core")
const fixture = JSON.parse(readFileSync(new URL("./fixtures/coleccion.json", import.meta.url), "utf8"))
const url = process.env.CU04_BROWSER_URL ?? "http://127.0.0.1:5173"
const pdf = process.argv[2]
const noteFile = process.argv[3]
assert.ok(pdf && noteFile, "Indica las rutas del PDF y la nota impresas por la demo")
const note = readFileSync(noteFile, "utf8")
assert.equal(note, fixture.note, "La nota de la demo debe coincidir con la fixture carácter por carácter")

const engines = [
  ...(process.env.CU04_FIREFOX ? [[firefox, process.env.CU04_FIREFOX]] : []),
  ...(process.env.CU04_CHROMIUM ? [[chromium, process.env.CU04_CHROMIUM]] : []),
]
assert.ok(engines.length, "Configura CU04_FIREFOX o CU04_CHROMIUM con un navegador instalado")
for (const [engine, executablePath] of engines) {
  const browser = await engine.launch({ executablePath })
  try {
    for (const order of ["pdf-texto", "texto-pdf"]) {
    const page = await browser.newPage(engine === chromium ? { permissions: ["clipboard-write"] } : {})
    await page.goto(url)
    const editor = page.getByRole("textbox", { name: "Texto pegado" })
    await editor.waitFor()
    const addPdf = async () => {
      await page.locator('input[type="file"]').setInputFiles(pdf)
      await page.getByRole("list", { name: "Fuentes documentales" }).getByText(fixture.filename).waitFor()
    }
    const addText = async () => {
      if (engine === chromium) {
        await page.evaluate(text => navigator.clipboard.writeText(text), note)
        await editor.focus()
        await page.keyboard.press("Control+V")
      } else await editor.fill(note)
      assert.equal(await editor.inputValue(), note)
      await page.getByRole("button", { name: "Añadir texto", exact: true }).click()
      await page.getByRole("status").filter({ hasText: "Texto añadido" }).waitFor()
    }
    if (order === "pdf-texto") { await addPdf(); await addText() }
    else { await addText(); await addPdf() }
    const selectAll = page.getByRole("checkbox", { name: "Seleccionar todos los campos disponibles" })
    if (await selectAll.isChecked()) await selectAll.uncheck()
    await page.getByText("Tratamiento del Tumor", { exact: true }).click()
    await page.getByRole("checkbox", { name: /367/ }).check()
    await page.getByRole("checkbox", { name: /único paciente/ }).check()
    let result
    page.on("response", async response => {
      if (new URL(response.url()).pathname.endsWith("/result")) result = await response.json()
    })
    await page.getByRole("button", { name: "Iniciar extracción" }).click()
    const suggestions = page.getByRole("region", { name: "Sugerencias para revisión" })
    await suggestions.getByText(fixture.date, {exact: true}).waitFor()
    assert.deepEqual(result.sources.map(source => source.kind), order === "pdf-texto" ? ["pdf", "texto"] : ["texto", "pdf"])
    const selector = page.getByRole("combobox", { name: "Fuente documental" })
    await suggestions.getByRole("button", { name: /Abrir contexto de texto/ }).press("Enter")
    const original = page.getByRole("region", { name: "Texto original" })
    await original.locator("pre").waitFor()
    assert.equal(await selector.inputValue(), "T1")
    assert.equal(await original.locator("pre").textContent(), fixture.note)
    assert.equal(await original.locator("mark").count(), 0)
    await page.getByRole("button", { name: "Volver al contexto" }).press("Enter")
    assert.equal(await suggestions.getByRole("button", { name: /Abrir contexto de texto/ }).evaluate(el => el === document.activeElement), true)
    await suggestions.getByRole("button", { name: /Abrir contexto PDF/ }).press("Enter")
    assert.equal(await selector.inputValue(), "D1")
    const pdfViewer = page.getByRole("region", { name: "Visor PDF" })
    assert.equal(await pdfViewer.getAttribute("data-tone"), "neutral", "El contexto asistido no debe presentarse como evidencia verificada")
    await pdfViewer.locator("canvas").waitFor()
    const highlight = pdfViewer.locator(".result-viewer-highlight")
    await highlight.waitFor()
    assert.equal(await highlight.count(), 1)
    const pdfContext = result.fields[0].suggestions[0].sourceBlocks.find(source => source.kind === "pdf")
    assert.ok(pdfContext.digitalBox, "El contexto PDF debe conservar la geometría entregada por DOC")
    const shownBox = await highlight.evaluate(element => Object.fromEntries(
      ["left", "top", "width", "height"].map(key => [key, parseFloat(element.style[key])]),
    ))
    const expectedBox = {
      left: pdfContext.digitalBox[0] * 100,
      top: pdfContext.digitalBox[1] * 100,
      width: (pdfContext.digitalBox[2] - pdfContext.digitalBox[0]) * 100,
      height: (pdfContext.digitalBox[3] - pdfContext.digitalBox[1]) * 100,
    }
    for (const key of Object.keys(expectedBox)) assert.ok(Math.abs(shownBox[key] - expectedBox[key]) < 0.001, key)
    await suggestions.getByRole("button", { name: /Abrir contexto de texto/ }).press("Enter")
    assert.equal(await selector.inputValue(), "T1")
    assert.equal(await original.locator("mark").count(), 0)
    await suggestions.getByRole("button", { name: /Abrir contexto PDF/ }).press("Enter")
    assert.equal(await selector.inputValue(), "D1")
    await highlight.waitFor()
    assert.equal(await highlight.count(), 1)
    await suggestions.getByRole("button", { name: "Confirmar sugerencia 1" }).click()
    await suggestions.getByText("Sugerencia confirmada", { exact: true }).waitFor()
    await page.getByRole("button", { name: "Cerrar ejecución", exact: true }).click()
    await page.getByRole("button", { name: "Descartar y cerrar" }).click()
    await editor.waitFor()
    await page.close()
    console.log(`${engine.name()} ${browser.version()} (${order}): sugerencia, resaltado PDF, T1, confirmación y cierre`)
    }
  } finally { await browser.close() }
}
