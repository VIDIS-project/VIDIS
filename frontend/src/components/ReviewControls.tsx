import { useEffect, useId, useRef, useState, type FormEvent } from "react"
import type { ResultField } from "../execution/service"
import type { ApplyReview, DisplayDecision, ReviewActionResult } from "../review/presentation"
import { optionLabels, originalOptionStates, type OptionState, type ReviewValue } from "../review/types"
import { Button } from "./ui/button"

const inputClass = "mt-1 w-full rounded-md border border-border bg-white px-2.5 py-1.5 text-sm"

function decimalDraft(value: number) {
  if (!Number.isFinite(value)) return ""
  if (Number.isInteger(value)) return BigInt(value).toString()
  // El contrato proyecta como números solo los valores representables exactamente.
  // Recupera el decimal exacto del cociente binario sin redondearlo ni usar exponentes.
  let numerator = Math.abs(value)
  let scale = 0
  while (!Number.isInteger(numerator)) {
    numerator *= 2
    scale += 1
  }
  const digits = (BigInt(numerator) * 5n ** BigInt(scale)).toString().padStart(scale + 1, "0")
  const sign = value < 0 ? "-" : ""
  return `${sign}${digits.slice(0, -scale)}.${digits.slice(-scale)}`
}

function initialDraft(field: ResultField, previous: DisplayDecision | undefined, remote: boolean): ReviewValue {
  if (previous?.kind === "correct" || previous?.kind === "confirm_suggestion") {
    if ("originalOrigins" in previous) {
      return previous.value?.kind === "checkbox" ? previous.value.options : previous.value?.value ?? ""
    }
    return previous.value
  }
  if (field.editor?.kind === "checkbox") {
    const original = originalOptionStates(field)
    return Object.fromEntries(Object.keys(field.editor.options ?? {}).map(code => [code, original?.[code] ?? "sin_determinar"]))
  }
  const value = typeof field.value === "string" || typeof field.value === "number" ? field.value : null
  if (remote && field.editor?.kind === "number" && typeof value === "number") return decimalDraft(value)
  return remote ? String(value ?? "") : value
}

function CorrectionForm({ field, previous, onSave, onCancel, onSuccess, blocked, remote }: {
  field: ResultField
  previous?: DisplayDecision
  onSave: ApplyReview
  onCancel: () => void
  onSuccess: () => void
  blocked: boolean
  remote: boolean
}) {
  const editor = field.editor!
  const controlId = useId()
  const form = useRef<HTMLFormElement>(null)
  const feedback = useRef<HTMLParagraphElement>(null)
  const [draft, setDraft] = useState(() => initialDraft(field, previous, remote))
  const [error, setError] = useState<string>()
  const choices = Object.entries(editor.options ?? {}).filter(([code]) => !editor.absenceCodes?.includes(code))

  useEffect(() => {
    if (remote) form.current?.querySelector<HTMLElement>("input:checked, select, textarea, input")?.focus({ preventScroll: true })
  }, [remote])

  useEffect(() => {
    if (remote && error) feedback.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" })
  }, [error, remote])

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (blocked) return
    const finish = (response: ReviewActionResult) => {
      if ("error" in response) setError(response.error)
      else onSuccess()
    }
    const response = onSave({ fieldId: field.id, kind: "correct", value: draft })
    if (response instanceof Promise) void response.then(finish)
    else finish(response)
  }

  const scalar = typeof draft === "string" || typeof draft === "number" ? String(draft) : ""
  const selectValue = choices.some(([code]) => code === scalar) ? scalar : ""
  const formClass = remote ? "mt-2 space-y-3 border-t border-border pt-3" :
    "mt-2 space-y-3 rounded-lg border border-border bg-background p-3.5"

  return (
    <form ref={form} onSubmit={save} className={formClass}>
      {["yesno", "radio", "dropdown"].includes(editor.kind) && (
        <label className="block text-sm font-medium">
          Valor corregido
          <select className={inputClass} value={selectValue} aria-disabled={blocked}
            onChange={event => {
              if (blocked) return
              const value = event.target.value
              setDraft(remote ? value : value ? Number(value) : null)
            }}>
            <option value="">Selecciona un valor</option>
            {choices.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
          </select>
        </label>
      )}
      {editor.kind === "checkbox" && (
        <fieldset className="divide-y divide-border">
          <legend className="mb-1 text-xs font-medium">Opciones corregidas</legend>
          {choices.map(([code, label]) => {
            const states = draft !== null && typeof draft === "object" ? draft : {}
            return <fieldset key={code} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-1.5">
              <legend className="sr-only">{label}</legend>
              <span aria-hidden="true" className="text-xs font-medium">{label}</span>
              <div className="flex flex-wrap gap-2">
                {(Object.keys(optionLabels) as OptionState[]).map(state => (
                  <label key={state} className="inline-flex items-center gap-1 text-xs">
                    <input type="radio" name={`${controlId}-${code}`} className="accent-primary"
                      aria-disabled={blocked} checked={(states[code] ?? "sin_determinar") === state}
                      onChange={() => { if (!blocked) setDraft({ ...states, [code]: state }) }} />
                    {optionLabels[state]}
                  </label>
                ))}
              </div>
            </fieldset>
          })}
        </fieldset>
      )}
      {editor.kind === "date_dmy" && (
        <div>
          <label htmlFor={controlId} className="block text-sm font-medium">Fecha corregida</label>
          <input id={controlId} type={remote ? "text" : "date"} className={inputClass} readOnly={blocked}
            placeholder={remote ? "DD/MM/AAAA" : undefined}
            aria-describedby={remote ? `${controlId}-format` : undefined}
            value={remote ? scalar : scalar.split("/").reverse().join("-")}
            onChange={event => setDraft(remote ? event.target.value : event.target.value.split("-").reverse().join("/") || null)} />
          {remote && <span id={`${controlId}-format`} className="block pt-1 text-xs font-normal text-muted">Formato DD/MM/AAAA</span>}
        </div>
      )}
      {editor.kind === "number" && <label className="block text-sm font-medium">
        Valor corregido{editor.unit && ` (${editor.unit})`}
        <input type="text" inputMode="decimal" className={inputClass} value={scalar} readOnly={blocked}
          onChange={event => setDraft(event.target.value)} />
      </label>}
      {editor.kind === "text" && <label className="block text-sm font-medium">
        Texto corregido
        <textarea rows={3} className={inputClass} value={scalar} readOnly={blocked}
          onChange={event => setDraft(event.target.value)} />
      </label>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" aria-disabled={blocked} className="min-h-9 px-3">Guardar decisión</Button>
        <Button variant="outline" className="min-h-9 px-3" aria-disabled={blocked}
          onClick={() => { if (!blocked) onCancel() }}>Cancelar</Button>
      </div>
      {error && <p ref={feedback} role="alert" className="review-error">{error}</p>}
    </form>
  )
}

export function ReviewControls({ field, previous, onReview, remote, blocked, invalidated, onStart, restoreFocus }: {
  field: ResultField
  previous?: DisplayDecision
  onReview: ApplyReview
  remote: boolean
  blocked: boolean
  invalidated: boolean
  onStart: () => void
  restoreFocus: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState<string>()
  const canAccept = remote ? !previous && field.value !== null :
    !previous || previous.kind === "correct" && field.value === null
  const canCorrect = field.editor && field.editor.kind !== "calc" && field.editor.kind !== "descriptive" &&
    field.preparationState !== "no_es_campo_de_entrada"

  function decide(kind: "accept" | "reject" | "undo" | "leave_empty") {
    if (blocked) return
    const finish = (response: ReviewActionResult) => setError("error" in response ? response.error : undefined)
    const response = onReview({ fieldId: field.id, kind })
    if (response instanceof Promise) void response.then(finish)
    else finish(response)
  }

  function cancelEdit() {
    setEditing(false)
  }

  return (
    <div className="mt-3 space-y-2">
      {editing ? <CorrectionForm field={field} previous={previous} onSave={onReview}
        onCancel={() => { cancelEdit(); restoreFocus() }} onSuccess={cancelEdit} blocked={blocked} remote={remote} /> : (
        <div className="flex flex-wrap gap-1.5">
          {canAccept && <Button aria-disabled={blocked} className="min-h-9 px-3" onClick={() => decide("accept")}>Aceptar</Button>}
          {previous?.kind !== "reject" && canCorrect && <Button variant="ghost" aria-disabled={blocked} className="min-h-9 px-3"
            onClick={() => {
              if (blocked) return
              onStart()
              setEditing(true)
              setError(undefined)
            }}>Corregir</Button>}
          {previous?.kind !== "reject" && <Button variant="ghost" aria-disabled={blocked} className="min-h-9 px-3"
            onClick={() => decide("reject")}>Rechazar</Button>}
          {remote && previous?.kind !== "leave_empty" && previous?.kind !== "reject" && <Button variant="ghost" aria-disabled={blocked}
            className="min-h-9 px-3" onClick={() => decide("leave_empty")}>Confirmar vacío</Button>}
          {(previous || invalidated && remote) && <Button variant="ghost" aria-disabled={blocked}
            className="min-h-9 px-3" onClick={() => decide("undo")}>Deshacer</Button>}
        </div>
      )}
      {error && !editing && <p role="alert" className="review-error">{error}</p>}
    </div>
  )
}
