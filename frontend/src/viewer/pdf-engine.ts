import type { PDFDocumentLoadingTask, PDFPageProxy, RenderTask, TextLayer } from "pdfjs-dist"
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url"

async function getEngine(): Promise<typeof import("pdfjs-dist")> {
  const engine = await import("pdfjs-dist")
  engine.GlobalWorkerOptions.workerSrc = workerUrl
  return engine
}

function openDocument(engine: Awaited<ReturnType<typeof getEngine>>, data: ArrayBuffer) {
  return engine.getDocument({ data, useWasm: false, useSystemFonts: true, useWorkerFetch: false, stopAtErrors: true })
}

export async function inspectPdfPages(file: File, signal: AbortSignal): Promise<number> {
  const engine = await getEngine()
  const data = await file.arrayBuffer()
  signal.throwIfAborted()
  const task = openDocument(engine, data)
  let destruction: Promise<void> | undefined
  const destroy = () => { destruction ??= task.destroy().catch(() => {}) }
  signal.addEventListener("abort", destroy, { once: true })
  try {
    return (await task.promise).numPages
  } finally {
    signal.removeEventListener("abort", destroy)
    destroy()
    await destruction
  }
}

export interface PdfDocument {
  pageCount: number
  pageWidth(page: number): Promise<number>
  renderPage(page: number, scale: number, container: HTMLElement): {
    promise: Promise<HTMLElement>
    cancel(): void
  }
}

export function loadPdf(reference: string, authorization?: string, onUnauthorized?: () => void): { promise: Promise<PdfDocument>; destroy(): Promise<void> } {
  const controller = new AbortController()
  let loadingTask: PDFDocumentLoadingTask | undefined
  let engine: typeof import("pdfjs-dist") | undefined

  async function load(): Promise<PdfDocument> {
    const url = new URL(reference, window.location.href)
    if (url.origin !== window.location.origin || !/^https?:$/.test(url.protocol)) {
      throw new Error("El PDF debe servirse desde la aplicación")
    }
    const response = await fetch(url, {
      mode: "same-origin", credentials: "omit", cache: "no-store", redirect: "error", signal: controller.signal,
      headers: authorization ? { Authorization: authorization } : undefined,
    })
    if (response.status === 401 && !controller.signal.aborted) onUnauthorized?.()
    if (!response.ok) throw new Error("PDF no disponible")
    const data = await response.arrayBuffer()
    engine = await getEngine()
    controller.signal.throwIfAborted()
    const pdfjs = engine
    loadingTask = openDocument(pdfjs, data)
    const document = await loadingTask.promise
    return {
      pageCount: document.numPages,
      pageWidth: async page => (await document.getPage(page)).getViewport({ scale: 1 }).width,
      renderPage: (page, scale, container) => renderPage(pdfjs, document.getPage(page), scale, container),
    }
  }

  return {
    promise: load(),
    async destroy() {
      controller.abort()
      try {
        await loadingTask?.destroy()
      } finally {
        engine?.TextLayer.cleanup()
      }
    },
  }
}

function renderPage(pdfjs: typeof import("pdfjs-dist"), pagePromise: Promise<PDFPageProxy>, scale: number, container: HTMLElement) {
  const canvas = container.ownerDocument.createElement("canvas")
  const layer = container.ownerDocument.createElement("div")
  layer.className = "pdf-text-layer"
  let page: PDFPageProxy | undefined
  let drawing: RenderTask | undefined
  let text: TextLayer | undefined
  let cancelled = false

  const promise = pagePromise.then(async current => {
    if (cancelled) throw new Error("Renderizado cancelado")
    page = current
    const viewport = page.getViewport({ scale })
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2)
    canvas.width = Math.ceil(viewport.width * pixelRatio)
    canvas.height = Math.ceil(viewport.height * pixelRatio)
    canvas.style.width = `${viewport.width}px`
    canvas.style.height = `${viewport.height}px`
    canvas.setAttribute("aria-hidden", "true")
    container.style.setProperty("--total-scale-factor", String(viewport.scale * viewport.userUnit))
    container.append(canvas, layer)
    drawing = page.render({
      canvas,
      viewport,
      transform: [pixelRatio, 0, 0, pixelRatio, 0, 0],
      annotationMode: pdfjs.AnnotationMode.DISABLE,
    })
    text = new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: layer, viewport })
    await Promise.all([drawing.promise, text.render()])
    return layer
  })

  return {
    promise,
    cancel() {
      if (cancelled) return
      cancelled = true
      drawing?.cancel()
      text?.cancel()
      page?.cleanup()
      canvas.remove()
      canvas.width = canvas.height = 0
      layer.remove()
    },
  }
}
