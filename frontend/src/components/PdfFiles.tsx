import { useId, useRef, useState } from "react"
import { Upload, X } from "lucide-react"
import { inspectPdfPages } from "../viewer/pdf-engine"
import { Button } from "./ui/button"

const mib = 1024 * 1024
const maxFiles = 8
const maxFileBytes = 20 * mib
const maxTotalBytes = 50 * mib
const maxPages = 50
const maxTotalPages = 100

export interface PdfFile {
  id: number
  file: File
  pages: number
}

export function PdfFiles({ files, onChange, onChecking, showList = true }: {
  showList?: boolean
  files: readonly PdfFile[]
  onChange: (files: PdfFile[]) => void
  onChecking: (checking: boolean) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const nextId = useRef(0)
  const checking = useRef(false)
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const help = useId()

  async function add(incoming: File[]) {
    if (checking.current || !incoming.length) return
    checking.current = true
    setBusy(true)
    onChecking(true)
    const accepted = [...files]
    const issues = []
    let bytes = files.reduce((total, item) => total + item.file.size, 0)
    let pages = files.reduce((total, item) => total + item.pages, 0)
    const deadline = AbortSignal.timeout(10_000)
    try {
      for (const file of incoming) {
        let issue
        let count = 0
        if (!/\.pdf$/i.test(file.name) || !["", "application/pdf", "application/octet-stream"].includes(file.type)) {
          issue = "solo se admiten archivos PDF"
        } else if (!file.size) {
          issue = "el archivo está vacío"
        } else if (file.size > maxFileBytes) {
          issue = "supera los 20 MiB por PDF"
        } else if (accepted.length >= maxFiles || bytes + file.size > maxTotalBytes) {
          issue = "la carga admite hasta 8 PDF y 50 MiB en total"
        } else {
          // FastAPI diagnostica los PDF que el visor no puede abrir o inspeccionar.
          if (!deadline.aborted) {
            count = await inspectPdfPages(file, deadline).catch(() => 0)
          }
          if (count > maxPages || pages + count > maxTotalPages) {
            issue = "la carga admite hasta 50 páginas por PDF y 100 en total"
          }
        }
        if (issue) issues.push(`${file.name} · ${issue}.`)
        else {
          accepted.push({ id: ++nextId.current, file, pages: count })
          bytes += file.size
          pages += count
        }
      }
      if (accepted.length !== files.length) onChange(accepted)
      setErrors(issues)
    } finally {
      checking.current = false
      setBusy(false)
      onChecking(false)
    }
  }

  return (
    <div className="space-y-3">
      <div data-testid="pdf-drop" className="space-y-2 rounded-lg border border-dashed border-primary/60 bg-primary-soft p-4"
        onDragOver={event => event.preventDefault()} onDrop={event => {
          event.preventDefault()
          void add(Array.from(event.dataTransfer.files))
        }}>
        <input ref={input} type="file" accept=".pdf,application/pdf" multiple hidden
          aria-label="Seleccionar PDF" aria-describedby={help} onChange={event => {
            const incoming = Array.from(event.currentTarget.files ?? [])
            event.currentTarget.value = ""
            void add(incoming)
          }} />
        <Button type="button" variant="outline" aria-describedby={help} disabled={busy}
          onClick={() => input.current?.click()}><Upload aria-hidden="true" /> Seleccionar PDF</Button>
        <p id={help} className="text-sm text-muted">
          También puedes arrastrarlos aquí. Hasta 8 PDF, 20 MiB y 50 páginas por archivo, 50 MiB y 100 páginas en total.
        </p>
        {busy && <p role="status" className="text-sm">Comprobando archivos…</p>}
      </div>
      {showList && files.length > 0 && <ul aria-label="PDF seleccionados" className="space-y-1">
        {files.map(({ file, id }, index) => <li key={id}
          className="flex items-center justify-between gap-2 rounded-md border border-border px-3 py-1">
          <span className="min-w-0 wrap-anywhere text-sm">{file.name}</span>
          <Button type="button" variant="ghost" disabled={busy} aria-label={`Quitar ${file.name} (archivo ${index + 1})`}
            onClick={() => onChange(files.filter(item => item.id !== id))}><X aria-hidden="true" /></Button>
        </li>)}
      </ul>}
      {errors.length > 0 && <ul role="alert" className="space-y-1 text-sm text-red-800">
        {errors.map((error, index) => <li key={index}>{error}</li>)}
      </ul>}
    </div>
  )
}
