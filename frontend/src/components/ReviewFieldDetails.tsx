import type { Condition, ReviewField } from "../review/contract"

export const incorporationLabels = {
  pendiente: "Pendiente de incorporación", excluida: "Excluida", proponible: "Proponible según la regla",
}
const validationLabels = { validado: "Validado", sin_valor: "Sin valor utilizable", incompatible: "Incompatible" }
const visibilityLabels = {
  aplica: "Aplica", no_aplica: "No aplica", pendiente_de_determinar: "Pendiente de determinar", sin_condicion: "Sin condición",
}
const sourceLabels = { automatica: "automática", humana: "humana", desconocida: "desconocida" }
const conditionLabels = { cumplida: "Cumplida", incumplida: "Incumplida", no_evaluable: "No evaluable" }

export function invalidationMessage(status: ReviewField | undefined, fieldLabel: (id: string) => string) {
  const cause = status?.invalidation
  return cause ? `Aprobación invalidada en la versión ${cause.atVersion} por un cambio en «${fieldLabel(cause.causedByFieldId)}».` : undefined
}

function ConditionDetails({ condition, fieldLabel }: { condition: Condition; fieldLabel: (id: string) => string }) {
  return <div className="space-y-1 pl-3">
    <p>{conditionLabels[condition.state]} · {condition.reason}</p>
    <p><code className="wrap-anywhere">{condition.expression}</code></p>
    {condition.operands.length > 0 && <ul className="space-y-0.5">
      {condition.operands.map((operand, index) => <li key={index}>
        {fieldLabel(operand.fieldId)}{operand.optionCode !== null && ` · opción ${operand.optionCode}`}
        {operand.value === null ? " · valor sin determinar" : ` = ${operand.value} · fuente ${sourceLabels[operand.source]}`}
      </li>)}
    </ul>}
  </div>
}

export function ReviewFieldDetails({ status, fieldLabel }: { status: ReviewField; fieldLabel: (id: string) => string }) {
  return <div className="space-y-1">
    <p>Validación vigente · {validationLabels[status.validation]}</p>
    <p>Visibilidad · {visibilityLabels[status.visibility.state]}</p>
    {status.visibility.description && <p>{status.visibility.description}</p>}
    {status.visibility.condition && <ConditionDetails condition={status.visibility.condition} fieldLabel={fieldLabel} />}
    {status.incorporation.condition && <div>
      <p>Condición de incorporación</p>
      <ConditionDetails condition={status.incorporation.condition} fieldLabel={fieldLabel} />
    </div>}
  </div>
}
