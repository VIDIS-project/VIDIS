import { useId, useState } from "react"
import type { Evidence, ResultField } from "../execution/service"
import type { Decision, EvidenceLink, ContextReference } from "../review/contract"
import type { ApplyReview } from "../review/presentation"
import { optionLabels, originalOptionStates, type OptionStates } from "../review/types"
import { sameEvidence } from "./ClinicalAlternatives"

const states = ["si", "no", "sin_determinar"] as const
const optionStyle = "flex cursor-pointer items-center gap-2 rounded-md border border-border px-3 py-2 text-sm has-[:checked]:border-primary has-[:checked]:bg-surface-muted"

function contexts(entries: { quote: Evidence; label: string }[]) {
  const sources: { quote: Evidence; labels: Set<string>; priority: number }[] = []
  for (const { quote, label } of entries) {
    const existing = sources.find(item => sameEvidence(item.quote, quote))
    if (existing) existing.labels.add(label)
    else sources.push({ quote, labels: new Set([label]), priority: sources.length })
  }
  const position = (quote: Evidence) => /^B(\d+)$/.exec(quote.bloque_id)?.[1]
  sources.sort((a, b) => "inicio" in a.quote || "inicio" in b.quote ? a.priority - b.priority :
    a.quote.documento_id.localeCompare(b.quote.documento_id) ||
    a.quote.pagina - b.quote.pagina || Number(position(a.quote)) - Number(position(b.quote)))
  const groups: { quotes: Evidence[]; labels: Set<string>; priority: number }[] = []
  for (const { quote, labels, priority } of sources) {
    const group = groups.at(-1)
    const previous = group?.quotes.at(-1)
    if (group && previous && !("inicio" in previous) && !("inicio" in quote) && previous.documento_id === quote.documento_id && previous.pagina === quote.pagina &&
        Number(position(quote)) === Number(position(previous)) + 1) {
      group.quotes.push(quote)
      labels.forEach(label => group.labels.add(label))
      group.priority = Math.min(group.priority, priority)
    } else groups.push({ quotes: [quote], labels, priority })
  }
  return groups.sort((a, b) => a.priority - b.priority)
}

export function SuggestionContext({ entries, multipleDocuments, onEvidence }: {
  entries: { quote: EvidenceLink; label?: string }[]
  multipleDocuments: boolean
  onEvidence: (quote: EvidenceLink, related?: readonly Evidence[]) => void
}) {
  const verified = entries.filter((entry): entry is { quote: Evidence; label?: string } => !("kind" in entry.quote))
  const unverified = entries.filter((entry): entry is { quote: ContextReference; label?: string } => "kind" in entry.quote)
  const groups = contexts(verified.map(({ quote, label }) => ({ quote, label: label ?? "" })))
  const [principal] = groups
  const quote = principal?.quotes[0]
  return <div className="space-y-2">
    {unverified.length > 0 && <><p className="text-sm font-medium">Respaldo sin verificar</p>
      <ul aria-label="Contextos con respaldo sin verificar" className="space-y-2">
      {unverified.map(({ quote, label }, index) => <li key={index} className="rounded-md bg-surface-muted p-3 text-sm">
        {label && <p className="text-xs font-medium text-muted">{label}</p>}
        {quote.kind === "pdf" && <p className="line-clamp-3">{quote.fragmento}</p>}
        <button type="button" className="underline" onClick={() => onEvidence(quote)}>
          {quote.kind === "pdf" ? `Abrir contexto PDF · ${quote.documento_id} · pág. ${quote.pagina}` :
            `Abrir contexto de texto · ${quote.bloque_id}`}
        </button>
      </li>)}
    </ul></>}
    {principal && quote && <>
    <section className="space-y-1 rounded-md bg-surface-muted p-3 text-sm">
      {!principal.labels.has("") && <p className="text-xs font-medium text-muted">{[...principal.labels].join(" · ")}</p>}
      <p className="line-clamp-3 whitespace-pre-line">{principal.quotes.map(item => item.fragmento).join("\n")}</p>
      <button type="button" className="underline" onClick={() => onEvidence(quote, principal.quotes.slice(1))}>
        {"inicio" in quote ? "Abrir texto" : `Abrir PDF · pág. ${quote.pagina}${multipleDocuments ? ` · ${quote.archivo}` : ""}`}
      </button>
    </section>
    <details className="text-sm">
      <summary className="cursor-pointer">Ampliar contexto</summary>
      {groups.map((group, index) => <div key={index} className="mt-2 border-l border-border pl-3">
        {!group.labels.has("") && <p className="text-xs font-medium text-muted">{[...group.labels].join(" · ")}</p>}
        <p className="whitespace-pre-line">{group.quotes.map(item => item.fragmento).join("\n")}</p>
        <button type="button" className="underline" onClick={() => onEvidence(group.quotes[0], group.quotes.slice(1))}>Abrir pasaje</button>
      </div>)}
    </details>
    </>}
  </div>
}

export function SuggestionOptions({ field, decision, invalidated, canConfirm, blocked, multipleDocuments, onEvidence, onReview }: {
  field: Pick<ResultField, "id" | "editor" | "suggestions" | "options"> & Partial<Pick<ResultField, "value" | "preparationState">>
  decision?: Decision
  invalidated?: boolean
  canConfirm: boolean
  blocked: boolean
  multipleDocuments: boolean
  onEvidence: (quote: EvidenceLink, related?: readonly Evidence[]) => void
  onReview?: ApplyReview
}) {
  const name = useId()
  const suggestions = field.suggestions ?? []
  const suggested = new Set(suggestions.map(item => String(item.value)))
  const reserved = new Set(field.editor?.absenceCodes ?? [])
  const multiple = field.editor?.kind === "checkbox"
  const options = Object.entries(field.editor?.options ?? {}).filter(([code]) => multiple || !reserved.has(code))
  const dropdown = options.length > 5
  const recorded = decision?.value
  const automatic = originalOptionStates(field)
  const [editing, setEditing] = useState(!decision)
  const [scalar, setScalar] = useState(recorded?.kind === "code" ? recorded.value :
    decision || suggested.size !== 1 ? "" : options.find(([code]) => suggested.has(code))?.[0] ?? "")
  const [checked, setChecked] = useState<OptionStates>(() => Object.fromEntries(options.map(([code]) => [
    code, reserved.has(code) ? "sin_determinar" : recorded?.kind === "checkbox" ? recorded.options[code] ?? "sin_determinar" :
      !decision && automatic?.[code] && automatic[code] !== "sin_determinar" ? automatic[code] :
        !decision && suggested.has(code) ? "si" : "sin_determinar",
  ])))
  const [error, setError] = useState<string>()
  const disabled = blocked || !canConfirm
  const relevant = suggestions.filter(item => multiple ? checked[String(item.value)] === "si" : String(item.value) === scalar)
  const entries = [...relevant, ...suggestions.filter(item => !relevant.includes(item))].flatMap(item =>
    [...item.evidence, ...(item.sourceBlocks ?? [])].map(quote => ({ quote, label: item.displayValue })))

  async function submit(action: "confirm" | "undo" | "reject") {
    if (!onReview) return
    const origins = relevant.map(({ resultId, mentionId }) => ({ resultId, mentionId }))
    const acceptsAutomatic = !decision && multiple && !!automatic && field.value != null &&
      field.preparationState === "validado" && suggestions.length === 0 &&
      options.every(([code]) => checked[code] === (automatic[code] ?? "sin_determinar"))
    const response = await onReview(action !== "confirm" ? { fieldId: field.id, kind: action } :
      acceptsAutomatic ? { fieldId: field.id, kind: "accept" } :
      { fieldId: field.id, kind: "correct", value: multiple ? checked : scalar, suggestionOrigins: origins })
    setError("error" in response ? response.error : undefined)
    if (action === "confirm" && !("error" in response)) setEditing(false)
  }

  return <section aria-label={suggestions.length ? "Sugerencias para revisión" : "Revisión del campo"} className="mt-3 space-y-3">
    {editing ? <>
      <h4 className="text-sm font-semibold">Revisar valor</h4>
      {dropdown && !multiple ? <select aria-label="Valor del campo" className="app-input w-full rounded-md border border-border px-3 py-2"
        disabled={disabled} value={scalar} onChange={event => setScalar(event.target.value)}>
        <option value="">Selecciona una opción</option>
        {options.map(([code, label]) => <option key={code} value={code}>{label}{suggested.has(code) ? " · Sugerida por IA" : ""}</option>)}
      </select> : <div className="space-y-2">
        {options.map(([code, label]) => multiple ? <fieldset key={code} className="space-y-1">
          <legend className="text-sm font-medium">{label}{suggested.has(code) && <span className="ml-2 text-xs text-muted">Sugerida por IA</span>}</legend>
          <div className="flex flex-wrap gap-1">
            {states.map(state => <label key={state} className={optionStyle}>
              <input type="radio" name={`${name}-${code}`} checked={checked[code] === state} disabled={disabled || reserved.has(code)}
                onChange={() => setChecked(current => ({ ...current, [code]: state }))} />
              {optionLabels[state]}
            </label>)}
          </div>
        </fieldset> : <label key={code} className={optionStyle}>
          <input type="radio" name={name} checked={scalar === code} disabled={disabled} onChange={() => setScalar(code)} />
          {label}{suggested.has(code) && <span className="ml-auto text-xs text-muted">Sugerida por IA</span>}
        </label>)}
      </div>}
    </> : recorded?.kind === "checkbox" ? <dl className="divide-y divide-border text-sm">
      {options.map(([code, label]) => <div key={code} className="flex justify-between gap-2 py-1">
        <dt>{label}</dt><dd>{optionLabels[recorded.options[code] ?? "sin_determinar"]}</dd>
      </div>)}
    </dl> : recorded?.kind === "code" ? <p className="text-lg font-semibold">{field.editor?.options?.[recorded.value] ?? recorded.value}</p> : null}
    <SuggestionContext entries={entries} multipleDocuments={multipleDocuments} onEvidence={onEvidence} />
    <div className="flex flex-wrap gap-3 text-sm font-medium">
      {editing && canConfirm && <button type="button" className="review-confirm rounded-md px-3 py-1.5"
        aria-disabled={disabled || (!multiple && !scalar)} disabled={disabled || (!multiple && !scalar)} onClick={() => void submit("confirm")}>Confirmar revisión</button>}
      {!editing && canConfirm && <button type="button" className="underline" disabled={blocked}
        onClick={() => setEditing(true)}>Editar</button>}
      {editing && !decision && canConfirm && <button type="button" className="underline" disabled={blocked}
        onClick={() => void submit("reject")}>Rechazar</button>}
      {(decision || invalidated) && canConfirm && <button type="button" className="underline" disabled={blocked}
        onClick={() => void submit("undo")}>Deshacer</button>}
    </div>
    {error && <p role="alert" className="review-error">{error}</p>}
  </section>
}
