import { useEffect, useRef, useState } from "react"
import type { ExecutionTextBlock } from "../execution/service"
import type { TextEvidence } from "../review/contract"

function locate(blockId: string, text: string, evidence?: TextEvidence) {
  if (!evidence || evidence.bloque_id !== blockId) return null
  const { inicio, fin, fragmento } = evidence
  const points = Array.from(text)
  if (!Number.isSafeInteger(inicio) || !Number.isSafeInteger(fin) ||
    inicio < 0 || inicio >= fin || fin > points.length || !fragmento.trim()) return null
  const before = points.slice(0, inicio).join("")
  const match = text.slice(before.length, before.length + points.slice(inicio, fin).join("").length)
  return match === fragmento ? { before, match, after: text.slice(before.length + match.length) } : null
}

type Highlight = { evidence: TextEvidence; returnFocus?: HTMLElement }

export function TextViewer({ block, highlight, contextReturn }: {
  block: ExecutionTextBlock; highlight?: Highlight; contextReturn?: HTMLElement
}) {
  const [original, setOriginal] = useState<{ block: ExecutionTextBlock; text: string | null }>()
  const marker = useRef<HTMLElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const returnFocus = highlight?.returnFocus ?? contextReturn

  useEffect(() => {
    if (contextReturn) heading.current?.focus()
  }, [contextReturn])
  const status = useRef<HTMLParagraphElement>(null)
  const text = original?.block === block ? original.text : undefined
  const location = typeof text === "string" ? locate(block.id, text, highlight?.evidence) : null

  useEffect(() => {
    const controller = new AbortController()
    void block.read(controller.signal).then(text => {
      if (!controller.signal.aborted) setOriginal({ block, text })
    }).catch(() => {
      if (!controller.signal.aborted) setOriginal({ block, text: null })
    })
    return () => controller.abort()
  }, [block])

  useEffect(() => {
    if (location) {
      marker.current?.scrollIntoView?.({ block: "nearest" })
      if (highlight?.returnFocus) marker.current?.focus({ preventScroll: true })
    } else if (text !== undefined && highlight?.returnFocus) {
      status.current?.focus()
    }
  }, [highlight, text, location?.before, location?.match, location?.after])

  return <section aria-label="Texto original" className="app-panel flex min-h-0 min-w-0 flex-col overflow-hidden">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border p-3">
      <h2 ref={heading} tabIndex={-1} className="text-lg font-semibold">Texto original</h2>
      <span className="text-sm text-muted">Bloque {block.id}</span>
    </div>
    <div className="min-h-0 flex-1 overflow-auto p-3">
      {text === undefined ? <p role="status">Cargando texto…</p> :
        text === null ? <p ref={status} role="alert" tabIndex={-1}>El texto original no está disponible.</p> :
          <>
            {highlight && !location && <p ref={status} role="status" tabIndex={-1}>Ubicación no disponible.</p>}
            <pre className="whitespace-pre-wrap wrap-anywhere text-sm leading-relaxed">{location ?
              <>{location.before}<mark ref={marker} tabIndex={-1} aria-label="Fragmento citado"
                className="rounded border border-current bg-amber-100 text-slate-950">{location.match}</mark>{location.after}</> : text}
            </pre>
          </>}
    </div>
    {returnFocus && <button type="button" className="m-2 self-start rounded p-2 text-sm text-primary hover:underline"
      onClick={() => returnFocus.focus()}>{highlight?.returnFocus ? "Volver a la evidencia" : "Volver al contexto"}</button>}
  </section>
}
