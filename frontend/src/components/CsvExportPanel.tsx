import { useEffect, useEffectEvent, useRef, useState, type FormEvent } from "react"
import { saveCsv, type CsvAvailability, type CsvExport, type CsvOperation, type CsvPreview } from "../execution/csv-export"
import { ReviewApiError } from "../review/remote-review"
import { Button } from "./ui/button"

const operations = { actualizacion: "Actualización", alta: "Alta con identificador explícito" }
const inputStyle = "mt-1 block w-full rounded-md border border-border bg-surface px-3 py-2"

export function CsvExportPanel({ service, version, onRefresh }: {
  service: CsvExport
  version: number
  onRefresh: () => void
}) {
  const [availability, setAvailability] = useState<CsvAvailability>()
  const [operation, setOperation] = useState<CsvOperation | "">("")
  const [context, setContext] = useState<Record<string, string>>({})
  const [identityConfirmed, setIdentityConfirmed] = useState(false)
  const [preview, setPreview] = useState<CsvPreview>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [stale, setStale] = useState(false)
  const [downloaded, setDownloaded] = useState(false)
  const [retry, setRetry] = useState(0)
  const lifetime = useRef<AbortController>(null)
  const previewText = useRef<HTMLPreElement>(null)
  const refreshAfterClose = useEffectEvent(onRefresh)

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    const { signal } = controller
    service.status(signal).then(status => {
      if (signal.aborted) return
      if (status.version !== version) {
        setStale(true)
        setError("La revisión ha cambiado. Actualízala para preparar el CSV.")
      } else {
        setAvailability(status)
      }
    }).catch(failure => {
      if (signal.aborted) return
      if (failure instanceof ReviewApiError && failure.status === 404) refreshAfterClose()
      setError(failure instanceof Error ? failure.message : "No se pudo consultar la disponibilidad del CSV.")
    })
    return () => controller.abort()
  }, [service, version, retry])

  useEffect(() => {
    if (preview) previewText.current?.focus()
  }, [preview])

  async function perform(action: (signal: AbortSignal) => Promise<void>) {
    const signal = lifetime.current?.signal
    if (!signal || signal.aborted || busy) return
    setBusy(true)
    setError(undefined)
    try {
      await action(signal)
    } catch (failure) {
      if (signal.aborted) return
      if (failure instanceof ReviewApiError && failure.status === 404) {
        setPreview(undefined)
        setStale(true)
        onRefresh()
      }
      if (failure instanceof ReviewApiError && failure.status === 409) {
        setPreview(undefined)
        setIdentityConfirmed(false)
        if (failure.code === "review_version_conflict") setStale(true)
      }
      setError(failure instanceof Error ? failure.message : "No se pudo completar la operación CSV.")
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }

  function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!availability?.available || !operation || !identityConfirmed || stale) return
    void perform(async signal => {
      const next = await service.preview({ expectedVersion: version, operation, context, identityConfirmed }, signal)
      if (next.version !== version || next.operation !== operation ||
        next.destination !== availability.destination || next.format !== availability.format) {
        setStale(true)
        throw new Error("La vista previa no corresponde a la revisión y el destino seleccionados.")
      }
      if (!signal.aborted) setPreview(next)
    })
  }

  function download() {
    if (!preview || downloaded || stale) return
    void perform(async signal => {
      const blob = await service.download(preview.previewId, signal)
      if (!signal.aborted) {
        saveCsv(blob, "cu04-sintetico.csv")
        setDownloaded(true)
      }
    })
  }

  return <section aria-label="Exportación CSV" className="mt-5 space-y-3 border-t border-border pt-4 text-sm">
    <h3 className="text-base font-semibold">Exportación CSV</h3>
    {error && <p role="alert" className="text-red-800">{error}</p>}
    {stale ? <Button variant="outline" type="button" onClick={onRefresh}>Actualizar revisión</Button> :
      !availability ? error ? <Button variant="outline" type="button" onClick={() => {
        setError(undefined)
        setRetry(retry + 1)
      }}>Volver a consultar</Button> : <p role="status" className="text-muted">Consultando disponibilidad…</p> :
      !availability.available ? <p role="status" className="text-muted">{availability.message}</p> : <>
        <p className="text-muted">El archivo es sensible. Custodia la copia y verifica el destino antes de importarla manualmente.</p>
        <dl className="flex flex-wrap gap-x-6 gap-y-1">
          <div><dt className="text-muted">Destino sintético</dt><dd className="font-semibold">{preview?.destination ?? availability.destination}</dd></div>
          <div><dt className="text-muted">Revisión</dt><dd className="font-semibold">Versión {version}</dd></div>
          {preview && <div><dt className="text-muted">Operación</dt><dd className="font-semibold">{operations[preview.operation]}</dd></div>}
        </dl>
        {preview ? <>
          <pre aria-label="Vista previa del CSV" ref={previewText} tabIndex={0}
            className="max-h-56 overflow-auto rounded-md border border-border bg-surface-muted p-3 whitespace-pre">{preview.csv}</pre>
          {downloaded && <p role="status" className="font-semibold text-primary">Pendiente de importación manual.</p>}
          <div className="flex flex-wrap gap-2">
            {!downloaded && <Button type="button" disabled={busy} onClick={download}>
              {busy ? "Descargando…" : "Confirmar y descargar CSV"}
            </Button>}
            <Button type="button" variant="outline" disabled={busy} onClick={() => {
              setPreview(undefined)
              setError(undefined)
              setDownloaded(false)
              setIdentityConfirmed(false)
            }}>Cambiar contexto</Button>
          </div>
        </> : <form onSubmit={prepare} className="space-y-3">
          <fieldset disabled={busy} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label>Operación<select className={inputStyle} value={operation} required
                onChange={event => {
                  setOperation(event.target.value as CsvOperation | "")
                  setIdentityConfirmed(false)
                }}>
                <option value="">Selecciona una operación</option>
                {availability.operations.map(item => <option key={item} value={item}>{operations[item]}</option>)}
              </select></label>
              {availability.contextFields.map(({ key, column }) => <label key={key}>{column}
                <input className={inputStyle} required maxLength={256} autoComplete="off" value={context[key] ?? ""}
                  onChange={event => {
                    setContext({ ...context, [key]: event.target.value })
                    setIdentityConfirmed(false)
                  }} />
              </label>)}
            </div>
            <label className="flex items-start gap-2">
              <input className="mt-1 accent-primary" type="checkbox" required checked={identityConfirmed}
                onChange={event => setIdentityConfirmed(event.target.checked)} />
              <span>He verificado el destino, la identidad y el contexto del registro para esta operación.</span>
            </label>
            <Button type="submit">{busy ? "Preparando…" : "Preparar vista previa"}</Button>
          </fieldset>
        </form>}
      </>}
  </section>
}
