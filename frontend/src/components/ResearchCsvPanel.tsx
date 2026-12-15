import { useEffect, useRef, useState } from "react"
import { saveCsv, type ResearchCsvExport, type ResearchCsvPreview } from "../execution/csv-export"
import { ReviewApiError } from "../review/remote-review"
import { Button } from "./ui/button"

export function ResearchCsvPanel({ service, version, onRefresh }: {
  service: ResearchCsvExport
  version: number
  onRefresh: () => void
}) {
  const [preview, setPreview] = useState<ResearchCsvPreview>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [stale, setStale] = useState(false)
  const lifetime = useRef<AbortController>(null)
  const previewText = useRef<HTMLPreElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (preview) previewText.current?.focus()
  }, [preview])

  async function perform(action: (signal: AbortSignal) => Promise<void>) {
    const signal = lifetime.current?.signal
    if (!signal || signal.aborted || busy || stale) return
    setBusy(true)
    setError(undefined)
    try {
      await action(signal)
    } catch (failure) {
      if (signal.aborted) return
      if (failure instanceof ReviewApiError) {
        if (failure.status === 404 || failure.status === 409) setPreview(undefined)
        if (failure.code === "review_version_conflict") setStale(true)
        if (failure.status === 404) onRefresh()
      }
      setError(failure instanceof Error ? failure.message : "No se pudo completar la exportación.")
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }

  return <section aria-label="CSV de investigación" className="app-panel space-y-3 p-5 text-sm sm:p-6">
    <h2 className="text-lg font-semibold">CSV de investigación</h2>
    {error && <p role="alert" className="text-red-800">{error}</p>}
    {version === 0 ? <p className="text-muted">Registra una decisión de revisión para preparar el CSV.</p> :
      stale ? <Button variant="outline" type="button" onClick={onRefresh}>Actualizar revisión para el CSV</Button> : <>
        <Button type="button" variant="outline" disabled={busy} onClick={() => void perform(async signal => {
          const next = await service.preview(version, signal)
          if (!signal.aborted) setPreview(next)
        })}>Previsualizar CSV</Button>
        {preview && <>
          <pre aria-label="Vista previa del CSV de investigación" tabIndex={0} ref={previewText}
            className="max-h-56 overflow-auto rounded-md border border-border bg-surface-muted p-3 whitespace-pre">{preview.csv}</pre>
          <Button type="button" disabled={busy} onClick={() => void perform(async signal => {
            const blob = await service.download(preview.previewId, signal)
            if (!signal.aborted) saveCsv(blob, "cu04-investigacion.csv")
          })}>Descargar CSV de investigación</Button>
        </>}
      </>}
  </section>
}
