import { useEffect, useId, useRef, useState, type Ref, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react"
import { ChevronDown, ChevronsLeftRight, LocateFixed } from "lucide-react"
import type { Evidence, ExecutionResult, ExecutionService, ResultField } from "../execution/service"
import { PdfViewer, type ViewerLocation } from "../viewer/PdfViewer"
import { TextViewer } from "../viewer/TextViewer"
import type { EvidenceLink, PdfEvidence, TextEvidence } from "../review/contract"

import { ClinicalAlternatives, ClinicalCoverage, EvidenceButton, sameEvidence } from "./ClinicalAlternatives"
import { incorporationLabels as serverIncorporationLabels, invalidationMessage, ReviewFieldDetails } from "./ReviewFieldDetails"
import type { ReviewField } from "../review/contract"
import { variableTone } from "./result-tone"
import { ResearchCsvPanel } from "./ResearchCsvPanel"
import { ReviewedSet } from "./ReviewedSet"
import { SuggestionContext, SuggestionOptions } from "./SuggestionOptions"
import { ReviewControls } from "./ReviewControls"
import { describeReview, invalidated, isServerReview, type ApplyReview, type DisplayDecision, type ReviewView } from "../review/presentation"
import { emptyReview, optionLabels, originalOptionStates, type FieldReview } from "../review/types"

const reviewLabels = {
  pending: "Por revisar", accepted: "Aceptada", rejected: "Rechazada",
}
const incorporationLabels = {
  pending: "Pendiente de incorporación", proposable: "Proponible en simulación", excluded: "Excluida",
}
const clinicalLabels = {
  respaldado: "Respaldado", ambiguo_o_insuficiente: "Ambiguo o insuficiente", contradictorio: "Contradictorio",
  no_encontrado: "No encontrado", negacion_documentada: "Negación documentada",
}
const preparationLabels: Record<ResultField["preparationState"], string> = {
  validado: "Validado",
  sin_dato: "Sin dato para preparar",
  pendiente: "Pendiente de resolución o revisión",
  incompatible: "Incompatible",
  no_es_campo_de_entrada: "Campo sin entrada manual",
}

function reviewCategory(state: FieldReview["state"]) {
  return state === "pending" || state === "rejected" ? state : "accepted"
}

function hasIssue(field: ResultField, review: ReviewView) {
  return field.clinicalState !== "respaldado" || field.preparationState !== "validado" ||
    invalidated(review, field.id)
}

function firstEvidenceFor(field?: ResultField) {
  return field?.evidence[0] ?? field?.clinicalResults?.flatMap(result =>
    result.mentions.flatMap(mention => mention.evidence))[0] ??
    field?.suggestions?.flatMap(suggestion => [...suggestion.evidence, ...(suggestion.sourceBlocks ?? [])])[0]
}

function isSuggestionContext(field: ResultField | undefined, evidence: EvidenceLink) {
  return field?.suggestions?.some(suggestion => suggestion.sourceBlocks?.includes(evidence)) ?? false
}

function locationFor(evidence: PdfEvidence, relatedEvidence?: readonly PdfEvidence[], evidenceVerified = true): ViewerLocation {
  return { documentId: evidence.documento_id, page: evidence.pagina, evidence, relatedEvidence, evidenceVerified }
}

function VariableResult({ field, selected, evidence, multipleDocuments, onSelect, onEvidence, review, decision, invalidated, onReview, selectionRef, blocked, serverStatus, fieldLabel, onEdit, restoreFocus }: {
  field: ResultField
  selected: boolean
  evidence?: Evidence
  multipleDocuments: boolean
  onSelect: () => void
  onEvidence: (evidence: EvidenceLink, related?: readonly Evidence[]) => void
  review: FieldReview
  decision?: DisplayDecision
  invalidated: boolean
  onReview?: ApplyReview
  selectionRef?: Ref<HTMLButtonElement>
  blocked: boolean
  serverStatus?: ReviewField
  fieldLabel: (id: string) => string
  onEdit: () => void
  restoreFocus: () => void
}) {
  const titleId = useId()
  const [suggestionError, setSuggestionError] = useState<string>()
  const codes = typeof field.value === "number" || (typeof field.value === "string" &&
    (field.editor?.kind === "yesno" || field.editor?.kind === "radio" || field.editor?.kind === "dropdown")) ? String(field.value) :
    Array.isArray(field.value) ? field.value.join(", ") : null
  const unknownOptions = field.options?.filter(option => option.state === "indeterminada")
  const results = field.clinicalResults ?? []
  const suggestions = field.suggestions ?? []
  const categorical = ["checkbox", "dropdown", "radio", "yesno"].includes(field.editor?.kind ?? "")
  const integrated = !!serverStatus && categorical && (suggestions.length > 0 || field.editor?.kind === "checkbox")
  const compare = field.clinicalState === "contradictorio" || results.some(result =>
    result.temporalSelectionPending || result.state === "contradictorio")
  const showMentions = results.length > 0 && (compare || results.length > 1 || results.some(result => {
    const candidates = result.mentions.filter(mention => mention.role === "candidato")
    return result.relations.length > 0 || candidates.length > 1 ||
      (field.preparationState === "pendiente" && field.value === null && candidates.length > 0)
  }))
  const mentionsTitle = compare ? "Alternativas clínicas" : "Menciones clínicas"
  const alternativeQuotes = showMentions ? results.flatMap(result => result.mentions.flatMap(mention => mention.evidence)) : []
  const suggestionQuotes = suggestions.flatMap(suggestion => suggestion.evidence)

  const otherQuotes = field.evidence.filter(
    quote =>
      !alternativeQuotes.some(item => sameEvidence(quote, item)) &&
      !suggestionQuotes.some(item => sameEvidence(quote, item))
  )
  const temporalPending = results.some(result => result.temporalSelectionPending)
  const temporalNotice = "Selección temporal pendiente."
  const reason = field.reason ?? (temporalPending ? temporalNotice : null)
  const invalidation = invalidationMessage(serverStatus, fieldLabel)
  const isCheckbox = !!serverStatus && field.editor?.kind === "checkbox"
  const tagged = decision && "originalOrigins" in decision ? decision : undefined
  const correctedOptions = tagged?.value?.kind === "checkbox" ? tagged.value.options : undefined
  const checkboxOptions = correctedOptions ?? originalOptionStates(field)

  const tone = variableTone(field.clinicalState, field.preparationState)
  const correction = decision?.kind === "correct" || decision?.kind === "confirm_suggestion" ? decision : undefined
  const candidate = correction ? correction.displayValue : field.displayValue
  const suppressedText = field.editor?.kind === "text" && serverStatus?.validation === "sin_valor" &&
    !invalidated && candidate !== null && (!decision || decision.kind === "accept" || decision.kind === "correct")
  const displayValue = suppressedText ? null : candidate
  const hasClinicalWarning = field.clinicalState !== "respaldado"
  const label = field.row === null ? field.label : `${field.row} · ${field.label}`
  const badge = integrated && tagged?.value ? "Confirmada" : serverStatus && review.state === "empty" ? "Vacío confirmado" :
    serverStatus && review.state === "corrected" ? "Corregida" : reviewLabels[reviewCategory(review.state)]

  return (
    <article aria-labelledby={titleId} data-tone={tone} data-selected={selected}
      className="app-panel result-variable p-4">
      <div className="flex items-start justify-between gap-3">
        <h3 id={titleId} className="min-w-0">
          <button ref={selectionRef} type="button" aria-label={`Seleccionar variable ${label}`}
            aria-pressed={selected} onClick={onSelect}
            className="flex max-w-full items-center gap-2 rounded text-left text-lg leading-snug font-semibold hover:text-primary">
            {field.row !== null && <span className="sr-only">{field.row} · </span>}
            <span>{field.label}</span>
            {selected && <LocateFixed aria-hidden="true" className="size-4 shrink-0 text-primary" />}
          </button>
        </h3>
        <span className="result-badge shrink-0 text-xs" data-tone="neutral">{badge}</span>
      </div>
      {serverStatus && <p className="mt-2 text-xs font-medium text-muted">{integrated ? decision ? "Revisión humana" : "Borrador por revisar" : decision?.kind === "confirm_suggestion" ? "Confirmación humana" : correction ? "Corrección humana" : "Resultado automático"}</p>}
      {!integrated && (displayValue !== null || !suggestions.length) && (!isCheckbox || !checkboxOptions || (field.value === null && !correction)) &&
        <p className={`text-xl font-semibold wrap-anywhere ${serverStatus ? "mt-0.5" : "mt-2"} ${displayValue === null ? "text-muted" : ""}`}>
          {displayValue ?? "Sin propuesta"}
        </p>}
      {!integrated && isCheckbox && checkboxOptions && (field.value !== null || correction || !suggestions.length) && <dl className="mt-1 divide-y divide-border text-sm">
        {Object.entries(checkboxOptions).map(([code, state]) => <div key={code} className="flex justify-between gap-2 py-1">
          <dt className="wrap-anywhere">{field.editor?.options?.[code] ?? code}</dt>
          <dd className={state === "sin_determinar" ? "shrink-0 text-muted" : "shrink-0 font-semibold"}>{optionLabels[state]}</dd>
        </div>)}
      </dl>}
      {!serverStatus && correction && <p className="mt-1 text-xs font-medium text-muted">Corrección humana</p>}
      {hasClinicalWarning && !suggestions.length && <p className="mt-2 text-sm"><span className="result-badge font-medium">{field.clinicalState ? clinicalLabels[field.clinicalState] : "Sin estado clínico"}</span></p>}
      {invalidated && <p className="mt-2 border-l-2 border-amber-400 pl-2 text-sm text-amber-900">
        {invalidation ?? "Decisión invalidada por un cambio en su dependencia."}
      </p>}
      {serverStatus && review.incorporation !== "proposable" && <p className="mt-1 text-xs text-muted">
        <span className="font-semibold">{serverIncorporationLabels[serverStatus.incorporation.state]}</span>
      </p>}
      {correction && (field.evidence.length > 0 || showMentions) &&
        <p className="mt-3 text-xs font-medium text-muted">Evidencia del resultado automático</p>}
      {integrated && <SuggestionOptions key={tagged?.version ?? 0}
        field={field} decision={tagged} invalidated={invalidated}
        canConfirm={!!onReview && field.preparationState !== "no_es_campo_de_entrada"}
        blocked={blocked} multipleDocuments={multipleDocuments} onEvidence={onEvidence} onReview={onReview} />}
      {suggestions.length > 0 && !categorical && <section aria-label="Sugerencias para revisión" className="mt-3 space-y-3">
        <h4 className="text-sm font-semibold">Sugerencias para revisión</h4>
        <p className="text-xs text-muted">Valores potencialmente aplicables. Requieren comprobación humana.</p>
        {suggestions.map((suggestion, index) => {
          const confirmed = tagged?.suggestionOrigins?.some(origin =>
            origin.resultId === suggestion.resultId && origin.mentionId === suggestion.mentionId)
          const status = confirmed ? "Sugerencia confirmada" :
            decision?.kind === "reject" ? "Sugerencia descartada al rechazar el campo" :
            decision?.kind === "correct" ? "Sugerencia sustituida por una corrección" :
            `Sugerencia ${index + 1} pendiente`
          const canConfirm = serverStatus && onReview && !confirmed &&
            (!decision || decision.kind === "confirm_suggestion")
          const quotes = suggestion.evidence.filter((quote, quoteIndex) =>
            !suggestion.evidence.slice(0, quoteIndex).some(item => sameEvidence(quote, item)) &&
            !suggestions.slice(0, index).some(item => item.evidence.some(prior => sameEvidence(quote, prior))))
          return <div key={`${suggestion.resultId}:${suggestion.mentionId}`}
            className="space-y-2 rounded-md border border-amber-400/50 p-3">
            <p className="text-xs font-medium text-muted">
              {status}
            </p>
            <p className="text-lg font-semibold wrap-anywhere">{suggestion.displayValue}</p>
            {suggestion.reviewRequired && <p className="text-sm font-medium">
              {suggestion.sourceBlocks?.length
                ? "Respaldo sin verificar. Comprueba el texto original antes de confirmar."
                : "Respaldo sin verificar. Localiza el dato en el documento antes de confirmar."}
            </p>}
            <SuggestionContext entries={[...(suggestion.sourceBlocks ?? []), ...quotes].map(quote => ({ quote }))}
              multipleDocuments={multipleDocuments} onEvidence={onEvidence} />
            {canConfirm && <button type="button" className="text-sm underline" disabled={blocked}
              onClick={async () => {
                const response = await onReview({ fieldId: field.id, kind: "confirm_suggestion",
                  suggestionOrigin: { resultId: suggestion.resultId, mentionId: suggestion.mentionId } })
                setSuggestionError("error" in response ? response.error : undefined)
              }}>Confirmar sugerencia {index + 1}</button>}

          </div>
        })}
        {suggestionError && <p role="alert" className="review-error">{suggestionError}</p>}
      </section>}
      {showMentions && <section aria-label={mentionsTitle} className="mt-3">
        <h4 className="text-sm font-semibold">{mentionsTitle}</h4>
        <ClinicalAlternatives results={results} evidence={evidence} evidenceShown={suggestionQuotes} fieldReason={reason} compare={compare} technical={false} multipleDocuments={multipleDocuments} onEvidence={onEvidence} />
      </section>}
      {otherQuotes.length > 0 && <ul className={correction ? "mt-1.5 space-y-1.5" : "mt-3 space-y-1.5"}>
        {otherQuotes.map((quote, index) => <li key={index}>
          <EvidenceButton quote={quote} selected={evidence} title={`Abrir evidencia ${index + 1}`}
            multipleDocuments={multipleDocuments} onEvidence={onEvidence} />
        </li>)}
      </ul>}
      {!field.evidence.length && !alternativeQuotes.length && !suggestionQuotes.length &&
        !suggestions.some(suggestion => suggestion.sourceBlocks?.length) && <p className="mt-3 text-sm text-muted">Sin evidencia documental.</p>}
      {onReview && !integrated && <ReviewControls field={field} previous={decision} onReview={onReview} remote={!!serverStatus}
        blocked={blocked} invalidated={invalidated} onStart={onEdit} restoreFocus={restoreFocus} />}
      <details className="group mt-3 border-t border-border pt-2.5 text-sm text-muted">
        <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded font-medium hover:text-primary [&::-webkit-details-marker]:hidden">
          <ChevronDown aria-hidden="true" className="size-4 group-open:rotate-180" />
          Detalles técnicos
        </summary>
        <div className="mt-2 space-y-1 pl-5">
          {reason && <p>{reason}</p>}
          {temporalPending && reason !== temporalNotice && <p>{temporalNotice}</p>}
          {suggestions.flatMap(suggestion => [...suggestion.evidence, ...(suggestion.sourceBlocks ?? [])].map((quote, index) =>
            <p key={`${suggestion.mentionId}:${index}`}>{suggestion.displayValue} · {"inicio" in quote ? `Texto [${quote.inicio}:${quote.fin}]` : "documento_id" in quote ? `${quote.documento_id} · Página ${quote.pagina} · Bloque ${quote.bloque_id}` : `Contexto · ${quote.bloque_id}`}</p>))}
          <p>{field.row !== null && `Fila ${field.row} · `}<code>{field.id}</code></p>
          {suppressedText && correction && <p>Valor de la corrección · {correction.displayValue}</p>}
          {(correction || suppressedText) && <p>Valor automático original: <span>{
            tagged?.originalValue?.kind === "checkbox" ? Object.entries(tagged.originalValue.options).map(([code, state]) =>
              `${field.editor?.options?.[code] ?? code}: ${optionLabels[state]}`).join(" · ") : field.displayValue ?? "Sin propuesta"
          }</span></p>}
          {codes && <p>Código REDCap: {codes}</p>}
          {!serverStatus && !!unknownOptions?.length && <p>Indeterminadas: {unknownOptions.map(option => option.label).join(", ")}</p>}
          {(!hasClinicalWarning || suggestions.length > 0) && <p>Estado clínico: <span>{field.clinicalState ? clinicalLabels[field.clinicalState] : "Sin estado clínico"}</span></p>}
          <p>Preparación: <span>{preparationLabels[field.preparationState]}</span></p>
          {serverStatus ? <>
            {review.incorporation === "proposable" && <p>{serverIncorporationLabels.proponible} · {review.note}</p>}
            <ReviewFieldDetails status={serverStatus} fieldLabel={fieldLabel} />
            {tagged && <p>Decisión humana · Versión {tagged.version} · <time dateTime={tagged.decidedAt}>{tagged.decidedAt}</time></p>}
            {serverStatus.invalidation?.previousDecision.displayValue && <p>
              Valor de la aprobación anterior · {serverStatus.invalidation.previousDecision.displayValue}
            </p>}
          </> : <>
            <p>Incorporación: <span>{incorporationLabels[review.incorporation]}</span></p>
            {field.visibility && <p>Visibilidad en el inventario: {field.visibility}.</p>}
            {onReview && review.note && <p>{review.note}</p>}
          </>}
          {showMentions && results.map(result => <ClinicalCoverage key={result.resultId} result={result} fieldReason={reason} />)}
          {!showMentions && results.length > 0 && <ClinicalAlternatives results={results} evidence={evidence} evidenceShown={suggestionQuotes} fieldReason={reason} compare={compare}
            multipleDocuments={multipleDocuments} onEvidence={onEvidence} />}
          {field.evidence.map((quote, index) => (
            <p key={index}>Evidencia {index + 1} · {"inicio" in quote ?
              `Bloque ${quote.bloque_id} · [${quote.inicio}:${quote.fin}]` :
              `${quote.documento_id} · Página ${quote.pagina} · Bloque ${quote.bloque_id}`}</p>
          ))}
        </div>
      </details>
    </article>
  )
}

export function ExecutionResults({ result, review = emptyReview, describeField, onReview, pendingField, actionsBlocked }: {
  result: ExecutionResult
  review?: ReviewView
  describeField: ExecutionService["describeField"]
  onReview?: ApplyReview
  pendingField?: string
  actionsBlocked?: boolean
}) {
  const [filter, setFilter] = useState("all")
  const [retainedField, setRetainedField] = useState<string>()
  const fieldLabel = (id: string) => result.fields.find(field => field.id === id)?.label ?? id
  const fields = result.fields.map(field => ({ field, review: describeReview(result, review, field, describeField) }))
  const reviewed = fields.filter(item => reviewCategory(item.review.state) !== "pending").length
  const visible = fields.filter(item => {
    if (item.field.id === retainedField) return true
    if (filter === "incidencias") return hasIssue(item.field, review)
    return filter === "all" || filter === reviewCategory(item.review.state)
  })
  const firstEvidence = firstEvidenceFor(result.fields[0])
  const firstDocument = result.documents[0]
  const [location, setLocation] = useState<ViewerLocation | null>(() =>
    firstEvidence && "documento_id" in firstEvidence && !("kind" in firstEvidence)
      ? locationFor(firstEvidence, undefined, !isSuggestionContext(result.fields[0], firstEvidence)) :
      firstDocument ? { documentId: firstDocument.id, page: 1 } : null)
  const [textHighlight, setTextHighlight] = useState<{ evidence: TextEvidence; returnFocus?: HTMLElement } | undefined>(
    () => firstEvidence && "inicio" in firstEvidence ? { evidence: firstEvidence } : undefined,
  )
  const [sourceId, setSourceId] = useState(() => result.sources?.find(item => item.available)?.id)
  const [contextReturn, setContextReturn] = useState<HTMLElement>()
  const sourceSelect = useRef<HTMLSelectElement>(null)
  const source = result.sources?.find(item => item.id === sourceId)
  const activeText = source?.textBlock ?? result.textBlock
  const sourceLimits = result.sources
    ? result.issues?.filter(issue => issue.code === "collection_context_omitted" || issue.code === "limited_reading") ?? []
    : []
  const [selectedId, setSelectedId] = useState(result.fields[0]?.id)
  const selectedField = result.fields.find(field => field.id === selectedId)
  const evidenceTone = selectedField && location?.evidence && location.evidenceVerified !== false
    ? variableTone(selectedField.clinicalState, selectedField.preparationState)
    : "neutral"
  const [split, setSplit] = useState(59)
  const layout = useRef<HTMLDivElement>(null)
  const panelId = useId()
  const selectionButtons = useRef(new Map<string, HTMLButtonElement>())
  const [focusTarget, setFocusTarget] = useState<string>()

  useEffect(() => {
    if (focusTarget === undefined) return
    selectionButtons.current.get(focusTarget)?.focus()
    setFocusTarget(undefined)
  }, [focusTarget])

  function selectField(field: ResultField, evidence: EvidenceLink | undefined = firstEvidenceFor(field), returnFocus?: HTMLElement, related?: readonly Evidence[]) {
    setSelectedId(field.id)
    if (result.sources) {
      setContextReturn(undefined)
      if (!evidence) {
        setTextHighlight(undefined)
        setLocation(current => current && { documentId: current.documentId, page: current.page })
        return
      }
      const id = "documento_id" in evidence ? evidence.documento_id : evidence.bloque_id
      const target = result.sources.find(item => item.id === id && item.available)
      if (!target) {
        setTextHighlight(undefined)
        setLocation(current => current && { documentId: current.documentId, page: current.page })
        return
      }
      setSourceId(id)
      if ("kind" in evidence || "documento_id" in evidence) {
        setContextReturn(returnFocus)
        if (returnFocus) sourceSelect.current?.focus()
      }
      setTextHighlight("inicio" in evidence ? { evidence, returnFocus } : undefined)
      if ("documento_id" in evidence) {
        setLocation(locationFor(evidence, related?.filter((item): item is PdfEvidence => "documento_id" in item),
          !("kind" in evidence)))
      }
      return
    }
    if (result.textBlock) {
      setContextReturn(evidence && "kind" in evidence && evidence.kind === "texto" &&
        evidence.bloque_id === result.textBlock.id ? returnFocus : undefined)
      setTextHighlight(evidence && "inicio" in evidence ? { evidence, returnFocus } : undefined)
    } else if (evidence && "documento_id" in evidence) {
      setLocation(locationFor(evidence, related?.filter((item): item is PdfEvidence => !("inicio" in item)),
        !isSuggestionContext(field, evidence)))
    } else setLocation(current => current && { documentId: current.documentId, page: current.page })
  }

  const reviewAndAdvance: ApplyReview = command => {
    if (isServerReview(review)) setRetainedField(command.fieldId)
    const advance = (response: Awaited<ReturnType<ApplyReview>>) => {
      if ("error" in response) return response
      setRetainedField(undefined)
      if (!response.changed || command.kind === "undo" || command.kind === "confirm_suggestion") {
        if (isServerReview(review)) setFocusTarget(command.fieldId)
        return response
      }
      const index = result.fields.findIndex(field => field.id === command.fieldId)
      const ordered = [...result.fields.slice(index + 1), ...result.fields.slice(0, index)]
      const next = ordered.find(field => describeReview(result, response.review, field, describeField).state === "pending")
      if (next) {
        if (filter === "accepted" || filter === "rejected" || (filter === "incidencias" && !hasIssue(next, response.review))) {
          setFilter("all")
        }
        selectField(next)
        setFocusTarget(next.id)
      } else if (isServerReview(review)) {
        setFocusTarget(command.fieldId)
      }
      return response
    }
    const response = onReview!(command)
    return response instanceof Promise ? response.then(advance) : advance(response)
  }

  function resize(value: number) {
    setSplit(Math.round(Math.min(75, Math.max(35, value))))
  }

  function resizeAtPointer(event: PointerEvent<HTMLDivElement>) {
    const bounds = layout.current?.getBoundingClientRect()
    if (bounds?.width) resize((event.clientX - bounds.left) / bounds.width * 100)
  }

  function resizeWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    const requested = { ArrowLeft: split - 3, ArrowRight: split + 3, Home: 35, End: 75 }
    if (!Object.hasOwn(requested, event.key)) return
    event.preventDefault()
    resize(requested[event.key as keyof typeof requested])
  }

  return (
    <div ref={layout} className="grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)_minmax(0,1fr)] gap-y-2 md:grid-cols-[minmax(0,var(--pdf-width))_16px_minmax(0,1fr)] md:grid-rows-[minmax(0,1fr)] md:gap-y-0"
      style={{ "--pdf-width": `calc((100% - 16px) * ${split / 100})` } as CSSProperties}>
      {result.sources ? <div className="flex min-h-0 flex-col gap-2">
        <label className="flex gap-2 text-sm">Fuente documental
          <select ref={sourceSelect} value={sourceId ?? ""} onChange={event => {
            const id = event.target.value
            setSourceId(id)
            setTextHighlight(undefined)
            setContextReturn(undefined)
            setLocation({ documentId: id, page: 1 })
          }}>
            {result.sources.map(item => <option key={item.id} value={item.id} disabled={!item.available}>
              {item.id} · {item.label}{item.available ? "" : " · Sin original disponible"}
            </option>)}
          </select>
        </label>
        {sourceLimits.length > 0 && <ul aria-label="Límites de las fuentes" tabIndex={0}
          className="max-h-24 shrink-0 space-y-0.5 overflow-auto rounded border border-border px-2 py-1 text-sm">
          {sourceLimits.map((issue, index) => <li key={index}>
            {issue.documentId && `${issue.documentId}${issue.page ? ` · pág. ${issue.page}` : ""} · `}{issue.message}
          </li>)}
        </ul>}
        {contextReturn && <button type="button" className="self-start text-sm underline"
          onClick={() => contextReturn.focus()}>Volver al contexto</button>}
        <div className="flex min-h-0 flex-1 flex-col [&>*]:flex-1">
          {activeText ? <TextViewer key={activeText.id} block={activeText} highlight={textHighlight} /> :
            <PdfViewer key={sourceId} documents={result.documents.filter(item => item.id === sourceId)}
              location={location?.documentId === sourceId ? location : source ? { documentId: source.id, page: 1 } : null}
              evidenceTone={evidenceTone} onNavigate={setLocation} />}
        </div>
      </div> : result.textBlock ? <TextViewer block={result.textBlock} highlight={textHighlight} contextReturn={contextReturn} /> :
        <PdfViewer documents={result.documents} location={location} evidenceTone={evidenceTone} onNavigate={setLocation} />}
      <div role="separator" aria-label="Redimensionar paneles" aria-orientation="vertical"
        aria-valuemin={35} aria-valuemax={75} aria-valuenow={split} aria-controls={panelId} tabIndex={0}
        className="hidden touch-none select-none items-center justify-center rounded text-muted hover:bg-primary-soft md:flex md:cursor-col-resize"
        onKeyDown={resizeWithKeyboard}
        onPointerDown={event => {
          if (event.button !== 0) return
          event.currentTarget.setPointerCapture(event.pointerId)
          resizeAtPointer(event)
        }}
        onPointerMove={event => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) resizeAtPointer(event)
        }}>
        <ChevronsLeftRight aria-hidden="true" className="size-3" />
      </div>
      <section id={panelId} aria-label="Variables extraídas"
        className="app-panel flex min-h-0 min-w-0 flex-col overflow-hidden">
        <div className="border-b border-border px-4 py-3 sm:px-5">
          <h2 className="text-lg font-semibold">Variables extraídas</h2>
          {onReview && <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-sm">
            <p aria-live="polite" className="font-medium text-muted">{reviewed} de {fields.length} variables revisadas</p>
            <label className="flex items-center gap-2">
              Filtrar variables
              <select className="rounded border border-border bg-white px-2 py-1" value={filter}
                aria-disabled={pendingField !== undefined}
                onChange={event => {
                  if (pendingField !== undefined) return
                  setFilter(event.target.value)
                  setRetainedField(undefined)
                }}>
                <option value="all">Todas</option>
                <option value="pending">Pendientes</option>
                <option value="accepted">Aceptadas</option>
                <option value="rejected">Rechazadas</option>
                <option value="incidencias">Con incidencias</option>
              </select>
            </label>
          </div>}
          {isServerReview(review) && <p className="mt-1 min-h-4 text-xs text-muted" role="status">
            {pendingField === "" ? "Actualizando revisión…" : pendingField ? `Guardando decisión · ${fieldLabel(pendingField)}…` : `Versión de revisión ${review.version}`}
          </p>}
        </div>
        <div className="min-h-0 flex-1 space-y-3 overflow-auto bg-surface-muted p-3">
          {visible.map(({ field, review: status }) => (
            <VariableResult key={field.id} field={field} selected={selectedId === field.id} evidence={selectedId === field.id ? textHighlight?.evidence ?? location?.evidence : undefined}
              multipleDocuments={result.documents.length > 1}
              serverStatus={isServerReview(review) ? review.fields.find(item => item.fieldId === field.id) : undefined}
              fieldLabel={fieldLabel} blocked={!!actionsBlocked || pendingField !== undefined}
              review={status} invalidated={invalidated(review, field.id)}
              onReview={onReview ? reviewAndAdvance : undefined}
              selectionRef={button => {
                if (button) selectionButtons.current.set(field.id, button)
                else selectionButtons.current.delete(field.id)
              }}
              onEdit={() => { if (isServerReview(review)) setRetainedField(field.id) }}
              restoreFocus={() => setFocusTarget(field.id)}
              decision={review.decisions.find(decision => decision.fieldId === field.id)}
              onSelect={() => selectField(field)} onEvidence={(evidence, related) => selectField(field, evidence,
                document.activeElement instanceof HTMLElement ? document.activeElement : undefined, related)} />
          ))}
          {!visible.length && <p className="p-4 text-sm text-muted">No hay variables que coincidan con el filtro.</p>}
        </div>
      </section>
    </div>
  )
}

export function ExecutionSummary({ result, review, describeField, onRefresh }: {
  result: ExecutionResult
  review: ReviewView
  describeField: ExecutionService["describeField"]
  onRefresh: () => void
}) {
  const fields = result.fields.map(field => ({ field, review: describeReview(result, review, field, describeField) }))
  const snapshot = isServerReview(review) ? review : undefined
  const proposed = snapshot ? [] : fields.filter(item => item.review.incorporation === "proposable")
  const corrected = snapshot?.fields.filter(field => field.state === "corrected").length
  const empty = snapshot?.fields.filter(field => field.state === "empty").length
  const invalidations = snapshot?.fields.filter(field => field.invalidation !== null).length
  const stateLabel = (state: FieldReview["state"]) => {
    if (snapshot && state === "corrected") return "Corregida"
    if (snapshot && state === "empty") return "Vacío confirmado"
    return reviewLabels[reviewCategory(state)]
  }
  const fieldLabel = (id: string) => result.fields.find(field => field.id === id)?.label ?? id
  const metrics = [
    { label: "Campos evaluados", value: fields.length },
    { label: "Aceptados", value: fields.filter(item => reviewCategory(item.review.state) === "accepted").length },
    { label: "Rechazados", value: fields.filter(item => reviewCategory(item.review.state) === "rejected").length },
    { label: "Pendientes", value: fields.filter(item => reviewCategory(item.review.state) === "pending").length },
  ]
  return (
    <div className="space-y-5">
      <dl className="app-panel grid grid-cols-2 gap-3 p-4 sm:grid-cols-4 sm:p-5">
        {metrics.map(metric => <div key={metric.label} className={snapshot ?
          "flex flex-col-reverse justify-end gap-1 border-s-2 border-border px-3 py-1" :
          "flex flex-col-reverse justify-end gap-1 rounded-lg bg-surface-muted px-3 py-3"}>
          <dt className="text-sm text-muted">{metric.label}</dt>
          <dd className="text-2xl leading-none font-semibold tabular-nums">{metric.value}</dd>
        </div>)}
      </dl>
      {snapshot && <div className="flex flex-wrap gap-x-5 gap-y-1 px-1 text-sm text-muted">
        <span>{corrected} {corrected === 1 ? "corrección" : "correcciones"}</span>
        <span>{empty} {empty === 1 ? "vacío confirmado" : "vacíos confirmados"}</span>
        <span>{invalidations} {invalidations === 1 ? "aprobación invalidada" : "aprobaciones invalidadas"}</span>
      </div>}
      {snapshot && result.researchCsv && <ResearchCsvPanel key={snapshot.version} service={result.researchCsv}
        version={snapshot.version} onRefresh={onRefresh} />}
      {snapshot ? <ReviewedSet result={result} set={snapshot.reviewedSet} onRefresh={onRefresh} /> :
        result.reviewFixture ? <section aria-label="Subconjunto proponible en la simulación" className="app-panel p-5 sm:p-6">
        <h2 className="text-lg font-semibold">Subconjunto proponible en la simulación</h2>
        <p className="mt-1 text-sm text-muted">Vista previa con reglas ficticias, sin autorización de incorporación.</p>
        {proposed.length ? <ul className="mt-3 space-y-1 text-sm">
          {proposed.map(({ field, review: status }) => <li key={field.id}>{field.label} · {status.value}</li>)}
        </ul> : <p className="mt-3 text-sm text-muted">Todavía no hay asignaciones proponibles.</p>}
      </section> : <section aria-label="Incorporación" className="app-panel p-5 sm:p-6">
        <h2 className="text-lg font-semibold">Incorporación deshabilitada</h2>
        <p className="mt-1 text-sm text-muted">Las decisiones se conservan durante esta ejecución.</p>
      </section>}
      <section aria-label="Variables de la ejecución" className="app-panel p-5 sm:p-6">
        <h2 className="text-lg font-semibold">Variables de la ejecución</h2>
        <ul className="mt-2 divide-y divide-border">
          {fields.map(({ field, review: status }) => {
            const serverStatus = snapshot?.fields.find(item => item.fieldId === field.id)
            const reason = invalidationMessage(serverStatus, fieldLabel)
            return <li key={field.id} className="py-3 text-sm">
              <span className="font-semibold">{field.label}</span>
              <span className="text-muted"> · {stateLabel(status.state)}</span>
              {reason ? <p className="mt-1 text-amber-900">{reason}</p> :
                invalidated(review, field.id) && <p>Decisión invalidada por un cambio en su dependencia.</p>}
              {serverStatus && serverStatus.incorporation.state !== "proponible" && <p className="mt-1 text-muted">
                <span className="font-medium">{serverIncorporationLabels[serverStatus.incorporation.state]}</span>
                      </p>}
            </li>
          })}
        </ul>
      </section>
    </div>
  )
}
