import { expect, test } from "vitest"
import { locateEvidence } from "./locate-evidence"

test("localiza únicamente el fragmento exacto en la capa de texto", () => {
  const layer = document.createElement("div")
  layer.innerHTML = "<span>Nota: Última consulta el&nbsp;12/05/2024. Cierre.</span>"
  const range = locateEvidence(layer, "Última consulta el 12/05/2024.")
  expect(range?.startContainer.textContent).toBe("Nota: Última consulta el\u00a012/05/2024. Cierre.")
  expect(range?.startOffset).toBe(6)
  expect(range?.endContainer).toBe(range?.startContainer)
  expect(range?.endOffset).toBe(36)
})

test.each([
  ["Duplicada. Duplicada.", "Duplicada."],
  ["Última consulta el 12/05/2024.", "Último seguimiento"],
  ["Texto real", ""],
])("omite el resaltado cuando la coincidencia no es inequívoca", (pageText, quote) => {
  const layer = document.createElement("div")
  layer.textContent = pageText
  expect(locateEvidence(layer, quote)).toBeNull()
})

test.each([
  ["<span style='left: 0'>Cita </span><span style='left: 600px'>separada.</span>", "Cita separada."],
  ["<span>Cita</span><br><span style='top: 600px'>separada.</span>", "Cita separada."],
  ["<span>Duplicada.</span><span>Duplicada.</span>", "Duplicada."],
])("omite citas formadas al unir tramos de texto o repetidas en distintos tramos", (markup, quote) => {
  const layer = document.createElement("div")
  layer.innerHTML = markup
  expect(locateEvidence(layer, quote)).toBeNull()
})

test("reconoce acentos canónicamente equivalentes y mantiene los offsets originales", () => {
  const layer = document.createElement("div")
  layer.textContent = "Tipo tumor: So\u0301lido. Cierre."
  const range = locateEvidence(layer, "Sólido.")
  expect(range?.toString()).toBe("So\u0301lido.")
  expect(range?.startOffset).toBe(12)
  expect(range?.endOffset).toBe(20)
})
