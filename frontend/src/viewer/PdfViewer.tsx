import { useEffect, useRef, useState, type ReactNode } from "react"
import { ChevronLeft, ChevronRight, Minus, MoveHorizontal, Plus } from "lucide-react"
import type { ExecutionDocument } from "../execution/service"
import type { PdfEvidence } from "../review/contract"
import { Button } from "../components/ui/button"
import { locateEvidence } from "./locate-evidence"
import { loadPdf, type PdfDocument } from "./pdf-engine"
import type { ResultTone } from "../components/result-tone"
import "./pdf-viewer.css"

export interface ViewerLocation {
  documentId: string
  page: number
  evidence?: PdfEvidence
  evidenceVerified?: boolean
  relatedEvidence?: readonly PdfEvidence[]
}

interface ViewerProps {
  documents: readonly ExecutionDocument[]
  location: ViewerLocation | null
  evidenceTone: ResultTone
  onNavigate: (location: ViewerLocation) => void
}

interface Highlight {
  left: number
  top: number
  width: number
  height: number
  relative?: boolean
  enclosingBlock?: boolean
}

// DOC-001 entrega fracciones de la página visible ya rotada, como el viewport de PDF.js.
function locateBox(box: PdfEvidence["ocrBox"]): Highlight[] {
  if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return []
  const [x0, y0, x1, y1] = box
  if (!(0 <= x0 && x0 < x1 && x1 <= 1 && 0 <= y0 && y0 < y1 && y1 <= 1)) return []
  return [{ left: x0 * 100, top: y0 * 100, width: (x1 - x0) * 100, height: (y1 - y0) * 100, relative: true }]
}

function PagePreview({ pdf, location, zoom }: {
  pdf: PdfDocument
  location: ViewerLocation
  zoom: number
}) {
  const { page, evidence } = location
  const container = useRef<HTMLDivElement>(null)
  const [state, setState] = useState<{ layer: HTMLElement } | "loading" | "failed">("loading")
  const [match, setMatch] = useState<{ location: ViewerLocation; boxes: Highlight[] } | null>(null)
  const highlights = match?.location === location ? match.boxes : null

  useEffect(() => {
    const surface = container.current!
    const job = pdf.renderPage(page, zoom / 100, surface)
    let active = true
    job.promise.then(layer => {
      if (active) setState({ layer })
    }, () => {
      if (!active) return
      job.cancel()
      setState("failed")
    })
    return () => {
      active = false
      job.cancel()
    }
  }, [pdf, page, zoom])

  useEffect(() => {
    if (typeof state === "string" || !evidence || !container.current) return

    const bounds = container.current.getBoundingClientRect()
    const boxes = [evidence, ...(location.relatedEvidence ?? [])].flatMap(item => {
      if (item.documento_id !== location.documentId || item.archivo !== evidence.archivo || item.pagina !== page) return []
      if (item.readingSource === "ocr") return locateBox(item.ocrBox)
      const block = locateBox(item.digitalBox)
      if (block.length) return block
      const exact = Array.from(locateEvidence(state.layer, item.fragmento)?.getClientRects?.() ?? [])
        .filter(rect => rect.width > 0 && rect.height > 0)
        .map(rect => ({ left: rect.left - bounds.left, top: rect.top - bounds.top, width: rect.width, height: rect.height }))
      return exact.length ? exact : locateBox(item.blockBox).map(box => ({ ...box, enclosingBlock: true }))
    })
    setMatch({ location, boxes })
    const box: Highlight | undefined = boxes[0]
    const first = box?.relative ? {
      left: box.left * bounds.width / 100, top: box.top * bounds.height / 100,
      width: box.width * bounds.width / 100, height: box.height * bounds.height / 100,
    } : box
    const scrollPane = container.current.closest<HTMLElement>("[data-pdf-scroll]")
    if (first && scrollPane) {
      const area = scrollPane.getBoundingClientRect()
      const left = first.left + bounds.left
      const top = first.top + bounds.top
      const outsideX = left < area.left || left + first.width > area.right
      const outsideY = top < area.top || top + first.height > area.bottom
      if (outsideX || outsideY) scrollPane.scrollBy({
        left: outsideX ? left - area.left - 16 : 0,
        top: outsideY ? top - area.top - 16 : 0,
      })
    }
  }, [state, location, page, evidence])

  return (
    <>
      {state === "loading" && <p role="status" className="p-3 text-muted">Cargando página…</p>}
      {state === "failed" && <p role="alert" data-tone="negative" className="result-viewer-error p-3">No se pudo mostrar la página del PDF.</p>}
      {highlights?.length === 0 && (
        <p role="status" className="pb-2 text-sm text-muted">No se pudo localizar el fragmento con fiabilidad en la página.</p>
      )}
      {highlights?.some(box => box.enclosingBlock) && (
        <p role="status" className="pb-2 text-sm text-muted">Se muestra el bloque de origen.</p>
      )}
      <div className="relative mx-auto w-max bg-white">
        <div ref={container} className="relative" />
        <div aria-hidden="true" className="pointer-events-none absolute inset-0">
          {highlights?.map((box, index) => <div key={index} className="result-viewer-highlight absolute" style={box.relative ? {
            left: `${box.left}%`, top: `${box.top}%`, width: `${box.width}%`, height: `${box.height}%`,
          } : box} />)}
        </div>
      </div>
    </>
  )
}

function PdfToolbar({ children }: { children: ReactNode }) {
  return <div role="group" aria-label="Herramientas del PDF"
    className="flex shrink-0 items-center gap-1 border-b border-border px-2 py-1.5 text-xs sm:gap-2">
    {children}
  </div>
}

const controlClass = "size-7 min-h-0 p-0"

function OpenPdf({ document, documentControl, location, onNavigate }: {
  document: ExecutionDocument
  documentControl: ReactNode
  location: ViewerLocation
  onNavigate: ViewerProps["onNavigate"]
}) {
  const [pdf, setPdf] = useState<PdfDocument | "failed" | null>(null)
  const [zoom, setZoom] = useState(100)
  const [fitWidth, setFitWidth] = useState(false)
  const [fittedZoom, setFittedZoom] = useState<{ page: number; percent: number }>()
  const [fitError, setFitError] = useState(false)
  const scrollPane = useRef<HTMLDivElement>(null)
  const { page } = location
  const loaded = pdf && pdf !== "failed" ? pdf : null
  const isValidPage = !!loaded && Number.isInteger(page) && page >= 1 && page <= loaded.pageCount
  const currentZoom = fitWidth && fittedZoom?.page === page ? fittedZoom.percent : zoom

  useEffect(() => {
    const task = loadPdf(document.pdfUrl, document.authorization, document.onUnauthorized)
    let active = true
    task.promise.then(result => {
      if (active) setPdf(result)
    }, () => {
      if (active) setPdf("failed")
    })
    return () => {
      active = false
      void task.destroy().catch(() => undefined)
    }
  }, [document.pdfUrl, document.authorization, document.onUnauthorized])

  useEffect(() => {
    const pane = scrollPane.current
    if (!fitWidth || !isValidPage || !loaded || !pane) return
    let active = true
    let observer: ResizeObserver | undefined
    loaded.pageWidth(page).then(width => {
      if (!active) return
      if (!Number.isFinite(width) || width <= 0) throw new Error("Ancho de página inválido")
      const measure = () => {
        if (!active) return
        const style = getComputedStyle(pane)
        const available = pane.clientWidth - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0)
        if (available > 0) {
          const percent = Math.max(1, Math.floor(100 * available / width))
          setFittedZoom(current => current?.page === page && current.percent === percent ? current : { page, percent })
        }
      }
      measure()
      observer = new ResizeObserver(measure)
      observer.observe(pane)
    }).catch(() => {
      if (!active) return
      setFitWidth(false)
      setFitError(true)
    })
    return () => {
      active = false
      observer?.disconnect()
    }
  }, [fitWidth, isValidPage, loaded, page])

  function adjustZoom(delta: number) {
    setFitWidth(false)
    setFitError(false)
    setZoom(Math.min(200, Math.max(50, currentZoom + delta)))
  }

  const goTo = (nextPage: number) => onNavigate({ documentId: document.id, page: nextPage })

  return (
    <>
      <PdfToolbar>
        {documentControl}
        {loaded && <>
          <div className="flex shrink-0 items-center gap-0.5">
            <Button variant="ghost" aria-label="Página anterior" title="Página anterior" className={controlClass}
              disabled={!isValidPage || page === 1} onClick={() => goTo(page - 1)}><ChevronLeft aria-hidden="true" /></Button>
            <span className="px-0.5 tabular-nums">
              <span aria-hidden="true">{isValidPage ? page : "–"} / {loaded.pageCount}</span>
              <span className="sr-only">{isValidPage ? `Página ${page} de ${loaded.pageCount}` : `${loaded.pageCount} páginas`}</span>
            </span>
            <Button variant="ghost" aria-label="Página siguiente" title="Página siguiente" className={controlClass}
              disabled={!isValidPage || page === loaded.pageCount} onClick={() => goTo(page + 1)}><ChevronRight aria-hidden="true" /></Button>
          </div>
          <div className="flex shrink-0 items-center gap-0.5 border-s border-border pl-1">
            <Button variant="ghost" aria-label="Reducir zoom" title="Reducir zoom" className={controlClass}
              disabled={!isValidPage || currentZoom <= 50} onClick={() => adjustZoom(-25)}><Minus aria-hidden="true" /></Button>
            <span aria-label="Zoom" className="whitespace-nowrap px-0.5 tabular-nums">{currentZoom} %</span>
            <Button variant="ghost" aria-label="Aumentar zoom" title="Aumentar zoom" className={controlClass}
              disabled={!isValidPage || currentZoom >= 200} onClick={() => adjustZoom(25)}><Plus aria-hidden="true" /></Button>
            <Button variant="ghost" aria-label="Ajustar al ancho" aria-pressed={fitWidth} title="Ajustar al ancho"
              className={`${controlClass} aria-pressed:bg-primary-soft`} disabled={!isValidPage}
              onClick={() => { setFitError(false); setFitWidth(true) }}><MoveHorizontal aria-hidden="true" /></Button>
          </div>
        </>}
      </PdfToolbar>
      {!pdf && <p role="status" className="p-4 text-sm text-muted">Cargando PDF…</p>}
      {pdf === "failed" && <p role="alert" data-tone="negative" className="result-viewer-error p-4 text-sm">PDF no disponible o ilegible.</p>}
      {loaded && (isValidPage ? (
        <div ref={scrollPane} className="min-h-0 flex-1 overflow-auto bg-background p-3 [scrollbar-gutter:stable]"
          tabIndex={0} data-pdf-scroll aria-label="Página del documento">
          {fitError && <p role="status" className="pb-2 text-sm text-muted">No se pudo ajustar el PDF al ancho.</p>}
          <PagePreview key={`${page}:${currentZoom}`} pdf={loaded} location={location} zoom={currentZoom} />
        </div>
      ) : <p role="alert" data-tone="negative" className="result-viewer-error p-4 text-sm">La página indicada por la evidencia no existe en el PDF.</p>)}
    </>
  )
}

export function PdfViewer({ documents, location, evidenceTone, onNavigate }: ViewerProps) {
  const evidence = location?.evidence
  const document = documents.find(item => item.id === location?.documentId &&
    (!evidence || item.filename === evidence.archivo))
  const documentControl = documents.length > 1 ? (
    <select aria-label="Documento" className="min-w-0 flex-1 truncate rounded border border-border px-1.5 py-1 font-medium"
      title={document?.filename} value={document?.id ?? ""}
      onChange={event => onNavigate({ documentId: event.target.value, page: 1 })}>
      {!document && <option value="" disabled>Seleccionar documento</option>}
      {documents.map(item => <option key={item.id} value={item.id}>{item.id} · {item.filename}</option>)}
    </select>
  ) : (
    <p className="min-w-0 flex-1 truncate px-1 font-medium" title={document?.filename}>{document?.filename ?? "Documento no disponible"}</p>
  )

  return (
    <section aria-label="Visor PDF" data-tone={evidenceTone} className="app-panel flex min-h-0 min-w-0 flex-col overflow-hidden">
      {document && location ? (
        <OpenPdf key={`${document.id}:${document.pdfUrl}`} document={document} documentControl={documentControl}
          location={location} onNavigate={onNavigate} />
      ) : <>
        <PdfToolbar>{documentControl}</PdfToolbar>
        <p role="alert" data-tone="negative" className="result-viewer-error p-4 text-sm">El documento indicado no está disponible en esta ejecución.</p>
      </>}
    </section>
  )
}
