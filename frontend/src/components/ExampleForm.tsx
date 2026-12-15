import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowRight, FileText } from "lucide-react"
import type { Example, ExecutionInput } from "../execution/service"
import { demoCatalog, type PresentationCatalog } from "../variables/catalog"
import { VariableSelector } from "./VariableSelector"
import { Button } from "./ui/button"
import { PdfFiles, type PdfFile } from "./PdfFiles"

interface ExampleFormProps {
  examples: readonly Example[]
  simulated: boolean
  catalog?: PresentationCatalog
  onRun: (input: ExecutionInput) => void
}

export function ExampleForm({ examples, simulated, catalog = demoCatalog, onRun }: ExampleFormProps) {
  const [selectedId, setSelectedId] = useState(examples[0]?.id ?? "")
  const [exampleFields, setExampleFields] = useState<ReadonlySet<string>>(() => new Set(catalog.exampleFieldIds))
  const [uploadFields, setUploadFields] = useState<ReadonlySet<string>>(
    () => new Set(catalog.exampleFieldIds.filter(field => catalog.uploadFieldIds.includes(field))),
  )
  const [singlePatient, setSinglePatient] = useState(false)
  const [missingDeclaration, setMissingDeclaration] = useState(false)
  const [mode, setMode] = useState<"example" | "pdf" | "text">(simulated ? "example" : "pdf")
  const [text, setText] = useState("")
  const [sources, setSources] = useState<({ kind: "pdf"; pdf: PdfFile } | { kind: "texto"; id: number; text: string })[]>([])
  const [editing, setEditing] = useState<number>()
  const [removing, setRemoving] = useState<string>()
  const [notice, setNotice] = useState("")
  const nextNote = useRef(0)
  const editor = useRef<HTMLTextAreaElement>(null)
  const rows = useRef(new Map<string, HTMLLIElement>())
  const [focusRow, setFocusRow] = useState<string>()
  const collection = !simulated ? catalog.collection : undefined
  const usingExample = mode === "example"
  const usingText = mode === "text"
  const length = Array.from(text).length
  const limits = catalog.text
  const maximum = limits ? Math.min(limits.maxCodePoints, limits.inferenceMaxCodePoints) : 0
  const tooLong = length > maximum
  const available = usingExample ? catalog.exampleFieldIds : catalog.uploadFieldIds
  const fieldIds = usingExample ? exampleFields : uploadFields
  const setFieldIds = usingExample ? setExampleFields : setUploadFields
  const [files, setFiles] = useState<PdfFile[]>([])
  const [checking, setChecking] = useState(false)
  const selected = examples.find(example => example.id === selectedId)
  const notes = sources.filter(item => item.kind === "texto")
  const original = notes.find(item => item.id === editing)?.text ?? ""
  const pendingDraft = collection && text !== original
  const noteTotal = notes.reduce((sum, item) => sum + (item.id === editing ? 0 : Array.from(item.text).length), 0) + length
  const noteTooLong = collection && (length > collection.maxNoteCodePoints || noteTotal > collection.maxTotalCodePoints)
  const canRun = (usingExample ? Boolean(selected) : collection ? sources.length > 0 && !pendingDraft && editing === undefined && !removing :
    usingText ? !!text.trim() && !tooLong : files.length > 0) && fieldIds.size > 0 && !checking
  const declaration = usingExample ? "el documento corresponde" : usingText ? "el texto corresponde" : collection ? "todas las fuentes corresponden" : "todos los PDF corresponden"

  function resetDeclaration() {
    setSinglePatient(false)
    setMissingDeclaration(false)
  }

  useEffect(() => {
    if (focusRow) {
      if (focusRow === "editor") editor.current?.focus()
      else rows.current.get(focusRow)?.focus()
      setFocusRow(undefined)
    }
  }, [focusRow])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canRun) return
    if (!singlePatient) {
      setMissingDeclaration(true)
      return
    }
    const source = usingExample ? { exampleId: selectedId } : collection ? {
      sources: sources.map(item => item.kind === "pdf" ? { kind: "pdf" as const, file: item.pdf.file } :
        { kind: "texto" as const, text: item.text }),
    } : usingText ? { text } : { files: files.map(item => item.file) }
    onRun({ ...source, singlePatient, fieldIds: [...fieldIds] })
  }

  return (
    <form onSubmit={submit} className="app-panel overflow-hidden">
      {!simulated && !collection && <fieldset hidden={mode !== "pdf"} className="space-y-3 px-6 pb-4">
        <legend className="mb-1 pt-5 text-lg font-semibold">Tus documentos PDF</legend>
        <p className="text-sm text-muted">Usa documentos propios en un entorno autorizado y con un modelo Ollama local seleccionado en Ajustes.</p>
        <PdfFiles files={files} onChange={items => {
          setFiles(items)
          resetDeclaration()
        }} onChecking={setChecking} />
      </fieldset>}
      {collection && !usingExample && <fieldset className="space-y-3 px-6 pb-4">
        <legend className="mb-1 pt-5 text-lg font-semibold">Tus documentos</legend>
        <PdfFiles showList={false} files={sources.flatMap(item => item.kind === "pdf" ? [item.pdf] : [])}
          onChecking={setChecking} onChange={items => {
            setSources(current => {
              const known = new Set(current.flatMap(item => item.kind === "pdf" ? [item.pdf.id] : []))
              return [...current, ...items.filter(pdf => !known.has(pdf.id)).map(pdf => ({ kind: "pdf" as const, pdf }))]
            })
            setNotice("PDF añadido a las fuentes")
            resetDeclaration()
          }} />
        <label htmlFor="collection-note" className="block text-sm font-medium">Texto pegado</label>
        <textarea id="collection-note" ref={editor} rows={4} spellCheck={false} autoComplete="off" value={text}
          aria-describedby="collection-count" aria-invalid={!!noteTooLong}
          className="w-full rounded-md border border-border bg-surface px-3 py-2"
          onChange={event => setText(event.target.value)} />
        <p id="collection-count" className="text-sm text-muted">{length} / {collection.maxNoteCodePoints} caracteres en esta nota · {noteTotal} / {collection.maxTotalCodePoints} en total</p>
        {noteTooLong && <p role="alert">La nota o el conjunto supera el límite de caracteres.</p>}
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={checking || !!removing || !text.trim() || !!noteTooLong ||
              (editing === undefined && notes.length >= collection.maxNotes)} onClick={() => {
            const id = editing ?? ++nextNote.current
            setSources(current => editing === undefined ? [...current, { kind: "texto", id, text }] :
              current.map(item => item.kind === "texto" && item.id === id ? { ...item, text } : item))
            if (editing === undefined || text !== original) resetDeclaration()
            setNotice(editing === undefined ? "Texto añadido" : "Texto actualizado")
            setEditing(undefined)
            setText("")
            setFocusRow("t" + id)
          }}>{editing === undefined ? "Añadir texto" : "Guardar cambios"}</Button>
          {(pendingDraft || editing !== undefined) && <Button type="button" variant="ghost" onClick={() => {
            setFocusRow(editing === undefined ? "editor" : "t" + editing)
            setEditing(undefined)
            setText("")
          }}>{editing === undefined ? "Descartar borrador" : "Cancelar edición"}</Button>}
        </div>
        <p className="text-sm text-muted">{notes.length} de {collection.maxNotes} notas añadidas.</p>
        {(pendingDraft || editing !== undefined) && <p className="text-sm">Guarda, añade o descarta el texto pendiente antes de iniciar la extracción.</p>}
        <p role="status" className="text-sm">{notice}</p>
        {sources.length > 0 && <ol aria-label="Fuentes documentales" className="space-y-2">
          {sources.map((item, index) => {
            const key = item.kind === "pdf" ? "p" + item.pdf.id : "t" + item.id
            const label = item.kind === "pdf" ? item.pdf.file.name : `texto de la fuente ${index + 1}`
            return <li key={key} tabIndex={-1} ref={element => {
              if (element) rows.current.set(key, element)
              else rows.current.delete(key)
            }} className="rounded-md border border-border bg-surface-muted p-3">
              <p className="text-sm font-medium">{index + 1} · {item.kind === "pdf" ? <>PDF · <span>{label}</span>{item.pdf.pages ? ` · ${item.pdf.pages} páginas` : ""}</> : "Texto"}</p>
              {item.kind === "texto" && <><p className="line-clamp-2 whitespace-pre-wrap wrap-anywhere text-sm">{Array.from(item.text).slice(0, 160).join("")}</p>
                <p className="text-sm text-muted">{Array.from(item.text).length} caracteres</p>
                <Button type="button" variant="ghost" aria-label={`Editar ${label}`} disabled={checking || !!pendingDraft || editing !== undefined || !!removing}
                  onClick={() => { setEditing(item.id); setText(item.text); editor.current?.focus() }}>Editar</Button></>}
              {removing === key ? <div className="flex gap-2">
                <Button type="button" variant="outline" disabled={checking} onClick={() => {
                  const next = sources[index + 1] ?? sources[index - 1]
                  setSources(current => current.filter(entry => entry !== item))
                  setRemoving(undefined)
                  setNotice("Fuente eliminada")
                  resetDeclaration()
                  setFocusRow(next ? next.kind === "pdf" ? "p" + next.pdf.id : "t" + next.id : "editor")
                }}>Confirmar eliminación</Button>
                <Button type="button" variant="ghost" onClick={() => { setRemoving(undefined); setFocusRow(key) }}>Conservar fuente</Button>
              </div> : <Button type="button" variant="ghost" aria-label={`Quitar ${label}`}
                disabled={checking || editing !== undefined || !!pendingDraft || !!removing} onClick={() => setRemoving(key)}>Quitar</Button>}
            </li>
          })}
        </ol>}
      </fieldset>}
      {!collection && limits && usingText && <fieldset className="space-y-2 px-6 pb-4">
        <legend className="mb-1 pt-5 text-lg font-semibold">Tu texto</legend>
        <label htmlFor="pasted-text" className="block text-sm font-medium">Texto pegado</label>
        <textarea id="pasted-text" rows={8} spellCheck={false} autoComplete="off" value={text}
          aria-describedby={tooLong ? "text-count text-limit-error" : "text-count"} aria-invalid={tooLong}
          className="w-full rounded-md border border-border bg-surface px-3 py-2"
          onChange={event => { setText(event.target.value); resetDeclaration() }} />
        <p id="text-count" className="text-sm text-muted">{length} / {maximum} caracteres</p>
        {tooLong && <p id="text-limit-error" role="alert" className="text-sm text-red-800">
          {length > limits.maxCodePoints ? "El bloque supera el límite de admisión." :
            "El bloque supera el presupuesto del motor local."} Reduce el texto para continuar.
        </p>}
      </fieldset>}
      <fieldset hidden={!usingExample} className="space-y-3 px-6 pb-4">
        <legend className="mb-1 pt-5 text-lg font-semibold">Documento de ejemplo</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {examples.map(example => (
            <label key={example.id} className="flex min-h-14 cursor-pointer items-center gap-2.5 rounded-lg border border-border bg-surface-muted p-3 has-checked:border-primary has-checked:bg-primary-soft">
              <input type="radio" name="example" value={example.id} checked={selectedId === example.id}
                onChange={() => { setSelectedId(example.id); resetDeclaration() }} className="size-4 shrink-0 accent-primary" />
              <FileText aria-hidden="true" className="size-5 shrink-0 text-primary" />
              <span className="min-w-0 text-sm leading-snug font-semibold">{example.title}</span>
            </label>
          ))}
        </div>
        {selected?.pdfUrl && <a className="inline-block text-sm font-medium text-primary underline underline-offset-2" href={selected.pdfUrl} target="_blank" rel="noreferrer">Abrir PDF de ejemplo</a>}
      </fieldset>
      {!simulated && (examples.length > 0 || limits) && <div className="flex flex-wrap gap-2 px-6 pb-4">
        {examples.length > 0 && !usingExample && <Button type="button" variant="outline" disabled={checking || !!pendingDraft || editing !== undefined || !!removing} onClick={() => {
          setMode("example")
          resetDeclaration()
        }}>Usar un ejemplo</Button>}
        {mode !== "pdf" && (!collection || usingExample) && <Button type="button" variant="outline" disabled={checking} onClick={() => {
          setMode("pdf")
          resetDeclaration()
        }}>{collection ? "Usar mis documentos" : "Cargar mis PDF"}</Button>}
        {!collection && limits && !usingText && <Button type="button" variant="outline" disabled={checking} onClick={() => {
          setMode("text")
          resetDeclaration()
        }}>Pegar texto</Button>}
      </div>}
      <VariableSelector catalog={catalog.groups} available={available} selected={fieldIds} onChange={setFieldIds} />
      <div className="border-t border-border px-6 py-4">
        <label className="flex items-start gap-2.5">
          <input type="checkbox" checked={singlePatient} onChange={event => {
            setSinglePatient(event.target.checked)
            setMissingDeclaration(false)
          }} aria-invalid={missingDeclaration}
            aria-describedby={missingDeclaration ? "patient-error" : undefined}
            className="mt-0.5 size-4 shrink-0 accent-primary" />
          <span>Confirmo que {declaration} a un único paciente.</span>
        </label>
        {missingDeclaration && <p id="patient-error" role="alert" className="mt-2 text-sm text-red-800">Confirma que {declaration} a un único paciente.</p>}
      </div>
      <div className="flex justify-end border-t border-border bg-surface-muted px-6 py-4">
        <Button type="submit" disabled={!canRun}>{simulated ? "Iniciar simulación" : "Iniciar extracción"} <ArrowRight aria-hidden="true" /></Button>
      </div>
    </form>
  )
}
