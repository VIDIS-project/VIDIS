import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { ExecutionResults } from "../components/ExecutionResults"
import { simulatedService } from "../execution/simulated-service"
import type { Evidence, ExecutionResult } from "../execution/service"
import { loadPdf, type PdfDocument } from "./pdf-engine"

vi.mock("./pdf-engine", () => ({ loadPdf: vi.fn() }))

const firstQuote: Evidence = {
  documento_id: "D1", archivo: "a.pdf", pagina: 1, bloque_id: "B1", fragmento: "Cita inicial.",
}
const secondQuote: Evidence = {
  documento_id: "D2", archivo: "b.pdf", pagina: 2, bloque_id: "B2", fragmento: "Segunda cita.",
}
const result: ExecutionResult = {
  documents: [
    { id: "D1", filename: "a.pdf", pdfUrl: "/a.pdf" },
    { id: "D2", filename: "b.pdf", pdfUrl: "/b.pdf" },
  ],
  fields: [{
    id: "tipo_tumor1", row: 309, label: "Tipo tumor", value: 1, displayValue: "Sólido",
    clinicalState: "respaldado", preparationState: "validado", incorporationState: "pendiente",
    reviewState: "pendiente", evidence: [firstQuote, secondQuote], reason: null,
  }],
}

function pdfDouble(pageCount: number) {
  const cancel = vi.fn()
  const destroy = vi.fn(async () => {})
  const renderPage = vi.fn<PdfDocument["renderPage"]>((page, _zoom, container) => {
    const layer = container.ownerDocument.createElement("div")
    layer.textContent = page === 2 ? "Segunda cita." : "Cita inicial."
    container.append(layer)
    return { promise: Promise.resolve(layer), cancel }
  })
  return { promise: Promise.resolve({ pageCount, pageWidth: async () => 500, renderPage }), cancel, destroy, renderPage }
}

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

test("abre la evidencia por identidad de documento, navega por páginas y libera ambos documentos", async () => {
  const user = userEvent.setup()
  const first = pdfDouble(1)
  const second = pdfDouble(2)
  vi.mocked(loadPdf).mockReturnValueOnce(first).mockReturnValueOnce(second)
  const view = render(<ExecutionResults describeField={simulatedService.describeField} result={result} />)
  const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
  await viewer.findByText("Página 1 de 1")

  await user.click(screen.getByRole("button", { name: /Abrir evidencia 2/ }))
  await viewer.findByText("Página 2 de 2")
  expect(vi.mocked(loadPdf).mock.calls).toEqual([["/a.pdf", undefined, undefined], ["/b.pdf", undefined, undefined]])
  expect(first.destroy).toHaveBeenCalledOnce()
  expect(first.cancel).toHaveBeenCalledOnce()
  expect((viewer.getByRole("combobox", { name: "Documento" }) as HTMLSelectElement).value).toBe("D2")

  await user.click(viewer.getByRole("button", { name: "Página anterior" }))
  expect(viewer.getByText("Página 1 de 2")).toBeTruthy()
  await user.click(viewer.getByRole("button", { name: "Aumentar zoom" }))
  expect(viewer.getByText("125 %")).toBeTruthy()
  await waitFor(() => expect(second.renderPage).toHaveBeenLastCalledWith(1, 1.25, expect.any(HTMLElement)))

  const separator = screen.getByRole("separator", { name: "Redimensionar paneles" })
  separator.focus()
  await user.keyboard("{ArrowRight}")
  expect(separator.getAttribute("aria-valuenow")).toBe("62")

  view.unmount()
  expect(second.destroy).toHaveBeenCalledOnce()
  expect(second.cancel).toHaveBeenCalledTimes(3)
})

test("un fallo de carga y uno de renderizado mantienen la variable y su cita disponibles", async () => {
  const user = userEvent.setup()
  const missing = { promise: Promise.reject(new Error("not found")), destroy: vi.fn(async () => {}) }
  const broken = pdfDouble(2)
  broken.renderPage.mockImplementationOnce(() => ({
    promise: Promise.reject(new Error("render failed")),
    cancel: broken.cancel,
  }))
  vi.mocked(loadPdf).mockReturnValueOnce(missing).mockReturnValueOnce(broken)
  render(<ExecutionResults describeField={simulatedService.describeField} result={result} />)
  expect((await screen.findByRole("alert")).textContent).toBe("PDF no disponible o ilegible.")
  expect(screen.getByText("Sólido")).toBeTruthy()
  await user.click(screen.getByRole("button", { name: /Abrir evidencia 2/ }))
  expect((await screen.findByRole("alert")).textContent).toBe("No se pudo mostrar la página del PDF.")
  expect(screen.getByText("Sólido")).toBeTruthy()
  expect(screen.getByText(secondQuote.fragmento)).toBeTruthy()
})

test("una referencia a otro documento nunca carga un PDF ajeno a la ejecución", () => {
  render(<ExecutionResults describeField={simulatedService.describeField} result={{
    ...result,
    fields: [{ ...result.fields[0], evidence: [{ ...firstQuote, documento_id: "D9" }] }],
  }} />)
  expect(screen.getByRole("alert").textContent).toContain("no está disponible en esta ejecución")
  expect(loadPdf).not.toHaveBeenCalled()
  expect(screen.getByText("Sólido")).toBeTruthy()
})

test("una página fuera del PDF mantiene la cita sin renderizar otra página", async () => {
  const pdf = pdfDouble(1)
  vi.mocked(loadPdf).mockReturnValueOnce(pdf)
  render(<ExecutionResults describeField={simulatedService.describeField} result={{
    ...result,
    fields: [{ ...result.fields[0], evidence: [{ ...firstQuote, pagina: 3 }] }],
  }} />)
  expect((await screen.findByRole("alert")).textContent).toContain("no existe en el PDF")
  expect(screen.getByRole("button", { name: /Abrir evidencia.*página 3/ })).toBeTruthy()
  expect(pdf.renderPage).not.toHaveBeenCalled()
})

test("cerrar mientras se carga el PDF cancela la tarea sin mostrar un resultado tardío", async () => {
  const destroy = vi.fn(async () => {})
  let finish!: (pdf: PdfDocument) => void
  const promise = new Promise<PdfDocument>(resolve => { finish = resolve })
  vi.mocked(loadPdf).mockReturnValueOnce({ promise, destroy })
  const view = render(<ExecutionResults describeField={simulatedService.describeField} result={result} />)
  expect(screen.getByText("Cargando PDF…")).toBeTruthy()
  view.unmount()
  const pdf = await pdfDouble(1).promise
  finish(pdf)
  await promise
  expect(destroy).toHaveBeenCalledOnce()
  expect(pdf.renderPage).not.toHaveBeenCalled()
})

test("una variable sin evidencia abre el documento sin atribuirle una cita ni un resaltado", async () => {
  vi.mocked(loadPdf).mockReturnValueOnce(pdfDouble(1))
  render(<ExecutionResults describeField={simulatedService.describeField} result={{
    ...result,
    fields: [{ ...result.fields[0], evidence: [] }],
  }} />)
  const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
  await viewer.findByText("Página 1 de 1")
  expect(screen.getByText("Sin evidencia documental.")).toBeTruthy()
  expect(screen.queryByRole("button", { name: /Abrir evidencia/ })).toBeNull()
  expect(viewer.queryByText("Fragmento localizado en la página.")).toBeNull()
})

test("volver a elegir la misma evidencia recupera su posición y el zoom recalcula su resaltado", async () => {
  const user = userEvent.setup()
  let scale = 1
  let scrollPane: HTMLElement | undefined
  const getClientRects = Object.getOwnPropertyDescriptor(Range.prototype, "getClientRects")
  Object.defineProperty(Range.prototype, "getClientRects", {
    configurable: true,
    value: () => [new DOMRect(30 * scale, 60 * scale - (scrollPane?.scrollTop ?? 0), 40 * scale, 12 * scale)],
  })
  const bounds = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockImplementation(function (this: HTMLElement) {
      return this === scrollPane ? new DOMRect(0, 0, 300, 150) :
        new DOMRect(0, -(scrollPane?.scrollTop ?? 0), 200 * scale, 400 * scale)
    })
  const pdf = pdfDouble(1)
  const draw = pdf.renderPage.getMockImplementation()!
  pdf.renderPage.mockImplementation((page, zoom, container) => {
    scale = zoom
    return draw(page, zoom, container)
  })
  vi.mocked(loadPdf).mockReturnValueOnce(pdf)

  try {
    const view = render(<ExecutionResults describeField={simulatedService.describeField} result={result} />)
    const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
    await waitFor(() => expect(view.container.querySelector(".result-viewer-highlight")).toBeTruthy())
    const pane = viewer.getByLabelText("Página del documento")
    scrollPane = pane
    const scrollBy = vi.fn((options?: ScrollToOptions | number, y = 0) => {
      pane.scrollTop += typeof options === "number" ? y : (options?.top ?? 0)
    })
    pane.scrollBy = scrollBy

    pane.scrollTop = 300
    await user.click(screen.getByRole("button", { name: /Abrir evidencia 1/ }))
    expect(scrollBy).toHaveBeenCalledOnce()
    expect(pane.scrollTop).toBe(44)
    expect(pdf.renderPage).toHaveBeenCalledOnce()

    const highlight = () => view.container.querySelector<HTMLElement>(".result-viewer-highlight")
    expect(highlight()?.style.width).toBe("40px")
    await user.click(viewer.getByRole("button", { name: "Aumentar zoom" }))
    await waitFor(() => expect(highlight()?.style.width).toBe("50px"))
    expect(highlight()?.style.top).toBe("75px")
    expect(viewer.queryByText("Fragmento localizado en la página.")).toBeNull()
  } finally {
    cleanup()
    bounds.mockRestore()
    if (getClientRects) Object.defineProperty(Range.prototype, "getClientRects", getClientRects)
    else Reflect.deleteProperty(Range.prototype, "getClientRects")
  }
})

test("una cita repartida entre tramos conserva su localizador y queda sin resaltado", async () => {
  const pdf = pdfDouble(1)
  const draw = pdf.renderPage.getMockImplementation()!
  pdf.renderPage.mockImplementation((page, zoom, container) => {
    const job = draw(page, zoom, container)
    return {
      ...job,
      promise: job.promise.then(layer => {
        layer.innerHTML = "<span>Cita </span><span>inicial.</span>"
        return layer
      }),
    }
  })
  vi.mocked(loadPdf).mockReturnValueOnce(pdf)

  const view = render(<ExecutionResults describeField={simulatedService.describeField} result={result} />)
  const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
  await viewer.findByText("No se pudo localizar el fragmento con fiabilidad en la página.")
  expect(screen.getByRole("button", { name: /Abrir evidencia.*página 1/ })).toBeTruthy()
  expect(screen.getByText("Cita inicial.")).toBeTruthy()
  expect(view.container.querySelector(".result-viewer-highlight")).toBeNull()
})

test.each([
  { fragmento: "Tipo tumor: Sólido.", digitalBox: [.125, .25, .75, .375] as const },
  { fragmento: "tumor: Sólido.", blockBox: [.125, .25, .75, .375] as const },
])("localiza el bloque por su geometría si PDF.js segmenta el texto ($fragmento)", async geometry => {
  const pdf = pdfDouble(1)
  const draw = pdf.renderPage.getMockImplementation()!
  pdf.renderPage.mockImplementation((page, zoom, container) => {
    const job = draw(page, zoom, container)
    return { ...job, promise: job.promise.then(layer => {
      layer.innerHTML = "<span>Tipo</span><span>tumor:</span><span>So&#x301;lido.</span>"
      return layer
    }) }
  })
  vi.mocked(loadPdf).mockReturnValueOnce(pdf)
  const quote: Evidence = {
    ...firstQuote, ...geometry,
  }
  const descriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollBy")
  Object.defineProperty(HTMLElement.prototype, "scrollBy", { configurable: true, value: vi.fn() })
  try {
    const view = render(<ExecutionResults describeField={simulatedService.describeField} result={{
      ...result, fields: [{ ...result.fields[0], evidence: [quote] }],
    }} />)
    const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
    await waitFor(() => {
      const box = view.container.querySelector<HTMLElement>(".result-viewer-highlight")
      expect(box?.style.left).toBe("12.5%")
      expect(box?.style.top).toBe("25%")
      expect(box?.style.width).toBe("62.5%")
    })
    expect(viewer.queryByText(/No se pudo localizar el fragmento/)).toBeNull()
    expect(!!viewer.queryByText("Se muestra el bloque de origen.")).toBe("blockBox" in geometry)
  } finally {
    cleanup()
    if (descriptor) Object.defineProperty(HTMLElement.prototype, "scrollBy", descriptor)
    else Reflect.deleteProperty(HTMLElement.prototype, "scrollBy")
  }
})

test("reúne el documento, la página y el zoom en una barra y reajusta el ancho al redimensionar", async () => {
  const user = userEvent.setup()
  const pdf = pdfDouble(1)
  vi.mocked(loadPdf).mockReturnValueOnce(pdf)
  const disconnect = vi.fn()
  let notifyResize: ResizeObserverCallback | undefined

  vi.stubGlobal("ResizeObserver", class {
    constructor(callback: ResizeObserverCallback) { notifyResize = callback }
    observe() {}
    disconnect = disconnect
  })

  try {
    const view = render(<ExecutionResults describeField={simulatedService.describeField} result={result} />)
    const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
    const toolbar = within(viewer.getByRole("group", { name: "Herramientas del PDF" }))
    await toolbar.findByText("Página 1 de 1")
    expect(toolbar.getByRole("combobox", { name: "Documento" })).toBeTruthy()
    expect(toolbar.getByRole("button", { name: "Página anterior" })).toBeTruthy()
    expect(toolbar.getByRole("button", { name: "Aumentar zoom" })).toBeTruthy()
    expect(viewer.queryByRole("heading", { name: "Visor PDF" })).toBeNull()
    expect(viewer.queryByText("Evidencia · Página 1")).toBeNull()

    const pane = viewer.getByLabelText("Página del documento")
    pane.style.padding = "12px"
    let width = 324
    Object.defineProperty(pane, "clientWidth", { get: () => width })
    await user.click(toolbar.getByRole("button", { name: "Ajustar al ancho" }))
    await waitFor(() => expect(pdf.renderPage).toHaveBeenLastCalledWith(1, 0.6, expect.any(HTMLElement)))

    width = 424
    act(() => notifyResize?.([], {} as ResizeObserver))
    await waitFor(() => expect(pdf.renderPage).toHaveBeenLastCalledWith(1, 0.8, expect.any(HTMLElement)))
    expect(toolbar.getByRole("button", { name: "Ajustar al ancho" }).getAttribute("aria-pressed")).toBe("true")

    await user.click(toolbar.getByRole("button", { name: "Aumentar zoom" }))
    expect(toolbar.getByRole("button", { name: "Ajustar al ancho" }).getAttribute("aria-pressed")).toBe("false")
    await waitFor(() => expect(pdf.renderPage).toHaveBeenLastCalledWith(1, 1.05, expect.any(HTMLElement)))
    view.unmount()
    expect(disconnect).toHaveBeenCalled()
  } finally {
    cleanup()
    vi.unstubAllGlobals()
  }
})

test("selecciona la cita OCR y conserva la página cuando sus coordenadas no son fiables", async () => {
  const user = userEvent.setup()
  const scan = pdfDouble(2)
  vi.mocked(loadPdf).mockReturnValueOnce(scan)
  const located = { ...secondQuote, readingSource: "ocr", ocrBox: [.1, .2, .5, .3] } as Evidence
  const unlocated = { ...located, fragmento: "Segunda cita", ocrBox: null }
  const view = render(<ExecutionResults describeField={simulatedService.describeField} result={{
    ...result,
    documents: [result.documents[1]],
    fields: [{ ...result.fields[0], evidence: [located, unlocated] }],
  }} />)
  const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
  await viewer.findByText("Página 2 de 2")
  await waitFor(() => {
    const box = view.container.querySelector<HTMLElement>(".result-viewer-highlight")
    expect(box?.style.left).toBe("10%")
    expect(box?.style.top).toBe("20%")
  })
  expect(screen.getAllByText(/· OCR/)).toHaveLength(2)
  await user.click(viewer.getByRole("button", { name: "Aumentar zoom" }))
  await waitFor(() => expect(view.container.querySelector(".result-viewer-highlight")).toBeTruthy())

  await user.click(screen.getByRole("button", { name: /Abrir evidencia 2/ }))
  await viewer.findByText(/No se pudo localizar el fragmento con fiabilidad/)
  expect(view.container.querySelector(".result-viewer-highlight")).toBeNull()
  expect(screen.getByText(unlocated.fragmento)).toBeTruthy()
  expect(viewer.getByText("Página 2 de 2")).toBeTruthy()
})

test("resalta los bloques localizables de un contexto aunque el primero no coincida con la capa de texto", async () => {
  const user = userEvent.setup()
  const descriptor = Object.getOwnPropertyDescriptor(Range.prototype, "getClientRects")
  Object.defineProperty(Range.prototype, "getClientRects", {
    configurable: true,
    value(this: Range) {
      return [new DOMRect(30, this.toString() === "Cirugía realizada." ? 60 : 90, 40, 12)]
    },
  })
  const pdf = pdfDouble(1)
  pdf.renderPage.mockImplementation((_page, _zoom, container) => {
    const layer = container.ownerDocument.createElement("div")
    layer.innerHTML = "<span>Cirugía realizada.</span><span>Alta tras tratamiento.</span>"
    container.append(layer)
    return { promise: Promise.resolve(layer), cancel: pdf.cancel }
  })
  vi.mocked(loadPdf).mockReturnValueOnce(pdf)

  try {
    const sourceBlocks = ["Encabezado sin coincidencia.", "Cirugía realizada.", "Alta tras tratamiento."]
      .map((fragmento, index) => ({ ...firstQuote, bloque_id: `B${index + 1}`, fragmento }))
    const view = render(<ExecutionResults describeField={simulatedService.describeField} result={{
      ...result,
      fields: [{ ...result.fields[0], evidence: [], suggestions: [{
        resultId: "C1", mentionId: "M1", value: 1, displayValue: "Cirugía",
        optionState: null, evidence: [], sourceBlocks, reviewRequired: true,
      }] }],
    }} />)
    const viewer = within(screen.getByRole("region", { name: "Visor PDF" }))
    await viewer.findByText("Página 1 de 1")
    viewer.getByLabelText("Página del documento").scrollBy = vi.fn()
    await user.click(screen.getByRole("button", { name: /Abrir PDF · pág. 1/ }))
    await waitFor(() => {
      const boxes = [...view.container.querySelectorAll<HTMLElement>(".result-viewer-highlight")]
      expect(boxes.map(box => box.style.top)).toEqual(["60px", "90px"])
    })
    expect(viewer.queryByText(/No se pudo localizar el fragmento/)).toBeNull()
  } finally {
    cleanup()
    if (descriptor) Object.defineProperty(Range.prototype, "getClientRects", descriptor)
    else Reflect.deleteProperty(Range.prototype, "getClientRects")
  }
})
