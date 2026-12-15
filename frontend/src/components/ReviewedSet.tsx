import { RedcapUpdatePanel } from "./RedcapUpdatePanel"
import { CsvExportPanel } from "./CsvExportPanel"
import type { ExecutionResult } from "../execution/service"
import type { Origin, ReviewedSet as SnapshotSet, Scalar } from "../review/contract"

const sourceLabels = { automatica_aceptada: "Propuesta automática aceptada", humana: "Corrección humana" }

function ScalarValue({ value, options, unit }: { value: Scalar; options?: Readonly<Record<string, string | undefined>> | null; unit?: string | null }) {
  const label = value.kind === "code" ? options?.[value.value] : value.kind === "number" ? unit : null
  return <span className="whitespace-pre-wrap wrap-anywhere"><strong>{value.value}</strong>{label && ` · ${label}`}</span>
}

function Origins({ origins }: { origins: Origin[] }) {
  if (!origins.length) return null
  return <ul className="space-y-0.5">
    {origins.map(({ resultId, mentionId }) => <li key={JSON.stringify([resultId, mentionId])}>
      Origen automático · {resultId}{mentionId !== null && ` · ${mentionId}`}
    </li>)}
  </ul>
}

export function ReviewedSet({ result, set, onRefresh }: { result: ExecutionResult; set: SnapshotSet; onRefresh: () => void }) {
  return <section aria-label="Conjunto revisado" className="app-panel p-5 sm:p-6">
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
      <h2 className="text-lg font-semibold">Conjunto revisado</h2>
      <span className="text-sm font-medium text-muted">Versión {set.reviewVersion}</span>
    </div>
    <p className="mt-1 text-sm text-muted">Asignaciones proponibles para esta versión.</p>
    {set.assignments.length ? <ul className="mt-3 divide-y divide-border border-y border-border">
      {set.assignments.map(assignment => {
        const field = result.fields.find(item => item.id === assignment.fieldId)
        const options = field?.editor?.options
        return <li key={assignment.fieldId} className="py-3 text-sm">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h3 className="font-semibold">{field?.label ?? assignment.fieldId}</h3>
            <span className="text-xs text-muted">{sourceLabels[assignment.source]}</span>
          </div>
          {assignment.kind === "scalar" ? <p className="mt-1">
            <ScalarValue value={assignment.value} options={options} unit={field?.editor?.unit} />
          </p> : <dl className="mt-1 max-w-md">
            {assignment.options.map(option => <div key={option.optionCode} className="flex justify-between gap-2 py-0.5">
              <dt>{options?.[option.optionCode] ? `${options[option.optionCode]} (${option.optionCode})` : `Opción ${option.optionCode}`}</dt>
              <dd className="shrink-0 font-semibold">{option.value} · {option.value === 1 ? "Sí" : "No"}</dd>
            </div>)}
          </dl>}
          <details className="mt-1.5 text-xs text-muted">
            <summary className="w-fit cursor-pointer font-medium hover:text-primary">Trazabilidad de la asignación</summary>
            <div className="mt-1 space-y-0.5 pl-3 wrap-anywhere">
              <p>{assignment.fieldId} · Decisión en versión {assignment.decisionVersion}</p>
              <p>Regla · {assignment.ruleRef}</p>
              {assignment.kind === "scalar" ? <Origins origins={assignment.origins} /> :
                assignment.options.filter(option => option.origins.length).map(option => <div key={option.optionCode}>
                  <p>Opción {option.optionCode}</p>
                  <Origins origins={option.origins} />
                </div>)}
            </div>
          </details>
        </li>
      })}
    </ul> : <p className="mt-3 text-sm text-muted">Todavía no hay asignaciones proponibles.</p>}
    <details className="mt-3 text-xs text-muted">
      <summary className="w-fit cursor-pointer font-medium hover:text-primary">Referencias del conjunto</summary>
      <div className="mt-1 space-y-0.5 pl-3 wrap-anywhere">
        <p>Entrega documental · {set.base.documentDeliveryId}</p>
        <p>Configuración · {set.base.configurationRef}</p>
        <p>Diccionario · {set.base.dictionaryRef}</p>
        <p>Versión de preparación · {set.base.preparationVersion}</p>
      </div>
    </details>
    {result.csvExport && <CsvExportPanel key={`csv-${set.reviewVersion}`} service={result.csvExport}
      version={set.reviewVersion} onRefresh={onRefresh} />}
    {result.redcapUpdate && <RedcapUpdatePanel key={`redcap-${set.reviewVersion}`} service={result.redcapUpdate}
      version={set.reviewVersion} onRefresh={onRefresh} />}
  </section>
}
