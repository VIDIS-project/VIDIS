import { useId } from "react"
import type { Evidence } from "../execution/service"
import type { ClinicalResult, DocumentedDate } from "../review/contract"

const polarityLabels = {
  afirmada: "Afirmada", negada: "Negada", sospechada: "Sospechada", indeterminada: "Indeterminada",
}
const subjectLabels = {
  paciente: "Paciente", familiar: "Familiar", otra_persona: "Otra persona", no_determinado: "Sujeto sin determinar",
}
const precisionLabels = {
  dia: "día", mes: "mes", anio: "año", periodo: "periodo", relativa: "relativa", indeterminada: "indeterminada",
}
const relationLabels = {
  contradiccion: "Contradicción", mismo_hecho: "Mismo hecho", hechos_distintos: "Hechos distintos", incierta: "Relación incierta",
}
const coverageLabels = {
  terminada: "Terminada", interrumpida: "Interrumpida", truncada: "Truncada", fallida: "Fallida",
}
const supportsLabels = { mencion: "Mención", fecha_hecho: "Fecha del hecho", contexto: "Contexto" }

export function sameEvidence(left: Evidence, right: Evidence) {
  if ("inicio" in left || "inicio" in right) {
    return "inicio" in left && "inicio" in right && left.bloque_id === right.bloque_id &&
      left.inicio === right.inicio && left.fin === right.fin && left.fragmento === right.fragmento
  }
  return left.documento_id === right.documento_id && left.pagina === right.pagina &&
    left.bloque_id === right.bloque_id && left.fragmento === right.fragmento
}

export function EvidenceButton({ quote, selected, title, multipleDocuments, onEvidence }: {
  quote: Evidence
  selected?: Evidence
  title: string
  multipleDocuments: boolean
  onEvidence: (quote: Evidence) => void
}) {
  const quoteId = useId()
  const text = "inicio" in quote
  const document = !text && multipleDocuments ? `${quote.documento_id} · ` : ""
  const source = !text && quote.readingSource === "ocr" ? " · OCR" : ""
  const position = text ? `Bloque ${quote.bloque_id} · [${quote.inicio}:${quote.fin}]` :
    `${document}Pág. ${quote.pagina}${source}`
  const description = text ? position : `${document}${quote.archivo} · página ${quote.pagina}${source}`
  return <button type="button" aria-label={`${title} · ${description}`}
    aria-describedby={quoteId} aria-pressed={!!selected && sameEvidence(selected, quote)} onClick={() => onEvidence(quote)}
    className="result-evidence flex w-full flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 rounded-md border border-border bg-surface-muted px-3 py-2 text-left text-sm hover:border-primary">
    <span id={quoteId} className="min-w-0 flex-1 basis-44 leading-relaxed wrap-anywhere line-clamp-2">{quote.fragmento}</span>
    <span className="text-xs text-muted">{position}</span>
  </button>
}

function dateLabel(date: DocumentedDate) {
  return `${date.expression} · precisión de ${precisionLabels[date.precision]}`
}

export function ClinicalAlternatives({ results, evidence, multipleDocuments, onEvidence, fieldReason, compare, evidenceShown = [], technical = true }: {
  results: readonly ClinicalResult[]
  evidenceShown?: readonly Evidence[]
  fieldReason: string | null
  compare: boolean
  technical?: boolean
  evidence?: Evidence
  multipleDocuments: boolean
  onEvidence: (quote: Evidence) => void
}) {
  return <div className="mt-2 space-y-3">
    {results.map((result, index) => {
      const mentions = result.mentions.map((mention, mentionIndex) => ({
        mention, label: `${mention.role === "candidato" ? (compare ? "Alternativa" : "Mención") : "Contexto"} ${mentionIndex + 1}`,
      }))
      const mentionLabel = (id: string) => mentions.find(item => item.mention.mentionId === id)?.label.toLowerCase() ?? id
      return <div key={result.resultId} className="space-y-2">
        {results.length > 1 && <h4 className="text-sm font-semibold">Resultado clínico {index + 1}</h4>}
        {result.temporalScope && <p className="text-xs text-muted">Ámbito temporal · {result.temporalScope}</p>}
        <ol className="divide-y divide-border border-y border-border">
          {mentions.map(({ mention, label }) => <li key={mention.mentionId} className="space-y-1.5 py-2">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 text-sm">
              <strong className="wrap-anywhere">{mention.value ? `${mention.value.value}${mention.unit ? ` ${mention.unit}` : ""}` : label}</strong>
              <span className="text-xs text-muted">{mention.value && `${label} · `}<span>{polarityLabels[mention.polarity]}</span></span>
            </div>
            {mention.factDate && <p className="text-xs text-muted">{dateLabel(mention.factDate)}</p>}
            {(mention.temporality || mention.subject !== "paciente") && <p className="text-xs text-muted">
              {[subjectLabels[mention.subject], mention.temporality].filter(Boolean).join(" · ")}
            </p>}
            {mention.evidence.map((quote, quoteIndex) => <div key={quoteIndex}>
              {!evidenceShown.some(item => sameEvidence(quote, item)) &&
                <EvidenceButton quote={quote} selected={evidence} title={`Abrir evidencia de ${label.toLowerCase()}`}
                  multipleDocuments={multipleDocuments} onEvidence={onEvidence} />}
              {quote.documentDate && <p className="mt-1 text-xs text-muted">Fecha del documento · {dateLabel(quote.documentDate)}</p>}
              {quote.supports.includes("contexto") && <p className="mt-1 text-xs text-muted">
                Respalda · {quote.supports.map(support => supportsLabels[support]).join(", ")}
              </p>}
            </div>)}
          </li>)}
        </ol>
        {result.relations.length > 0 && <ul className="space-y-0.5 text-xs text-muted">
          {result.relations.map((relation, relationIndex) => {
            const first = mentionLabel(relation.firstMentionId)
            const second = mentionLabel(relation.secondMentionId)
            const pair = first.startsWith("alternativa ") && second.startsWith("alternativa ") ?
              `las alternativas ${first.split(" ")[1]} y ${second.split(" ")[1]}` : `${first} y ${second}`
            return <li key={relationIndex}>{relationLabels[relation.kind]} entre {pair}.</li>
          })}
        </ul>}
        {technical && <ClinicalCoverage result={result} fieldReason={fieldReason} />}

      </div>
    })}
  </div>
}


export function ClinicalCoverage({ result, fieldReason }: { result: ClinicalResult; fieldReason: string | null }) {
  const ids = "documentIds" in result.coverage ? result.coverage.documentIds :
    [...result.coverage.evaluatedBlockIds, ...result.coverage.partialBlockIds]
  return <details className="text-xs text-muted">
    <summary className="w-fit cursor-pointer font-medium hover:text-primary">Cobertura documental</summary>
    <div className="mt-1 space-y-1 pl-3">
      {"accredited" in result.coverage && result.coverage.accredited === false && <p>Cobertura no acreditada.
        {!!result.coverage.sent?.length && ` Bloques enviados: ${result.coverage.sent.join(", ")}.`}</p>}
      <p>{result.coverage.outcome ? coverageLabels[result.coverage.outcome] : "Sin estado de cobertura"}
        {ids.length > 0 && ` · ${ids.join(", ")}`}</p>
      {result.evaluation === "definicion_insuficiente" && <p>Definición insuficiente</p>}
      {result.reason && result.reason !== fieldReason && <p>{result.reason}</p>}
      {result.coverage.issues.map((issue, index) => <p key={index}>
        {[issue.documentId, issue.page && `Pág. ${issue.page}`, issue.blockId, issue.reason, issue.effect].filter(Boolean).join(" · ")}
      </p>)}
    </div>
  </details>
}
