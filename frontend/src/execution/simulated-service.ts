import config from "../../../tests/fixtures/onco_309_342_367.json"
import followupPdf from "../../../tests/fixtures/onco_digital_seguimiento.pdf?url&no-inline"
import consultationPdf from "../../../tests/fixtures/onco_digital_consulta.pdf?url&no-inline"
import contradictionPdf from "../review/contradiccion-sintetica.pdf?url&no-inline"
import { contradictionEvidence, contradictionFilename } from "../review/fixtures"
import { changeReview, fieldReview } from "../review/simulated-review"
import { fieldsById } from "../variables/catalog"
import views from "./pilot-views.json"
import type { ExecutionService, ResultField } from "./service"

const examples = [
  { id: "seguimiento", documentId: "D1", title: "Seguimiento explícito", filename: "onco_digital_seguimiento.pdf", pdfUrl: followupPdf, view: "seguimiento" },
  { id: "consulta", documentId: "D1", title: "Consulta genérica", filename: "onco_digital_consulta.pdf", pdfUrl: consultationPdf, view: "consulta" },
  { id: "contradiccion", documentId: "D1", title: "Contradicción sintética", filename: contradictionFilename, pdfUrl: contradictionPdf, view: "seguimiento" },
] as const

function presentField(view: (typeof views)[keyof typeof views][number]): ResultField {
  const definition = config.fields.find(field => field.id === view.campo_id)
  const metadata = fieldsById.get(view.campo_id)
  if (!definition || !metadata) throw new Error("Campo del piloto desconocido")

  const { kind } = definition
  if (kind !== "dropdown" && kind !== "checkbox" && kind !== "date_dmy") throw new Error("Editor del piloto desconocido")
  const options: Record<string, string | undefined> | undefined = definition.options
  function optionLabel(code: number | string) {
    return options?.[code] ?? String(code)
  }

  const { valor: value, estado_clinico: clinicalState, estado_preparacion: preparationState,
    incorporacion: incorporationState } = view
  if (
    (clinicalState !== "respaldado" && clinicalState !== "ambiguo_o_insuficiente") ||
    (preparationState !== "validado" && preparationState !== "sin_dato" && preparationState !== "pendiente") ||
    incorporationState !== "pendiente"
  ) throw new Error("Estado del piloto desconocido")
  return {
    id: metadata.id,
    row: metadata.row,
    label: metadata.label,
    value,
    displayValue: Array.isArray(value) ? value.map(optionLabel).join(", ") :
      typeof value === "number" ? optionLabel(value) : value,
    clinicalState,
    preparationState,
    incorporationState,
    reviewState: "pendiente",
    evidence: view.evidencias,
    reason: view.motivo,
    editor: { kind, options },
    options: view.opciones && Object.entries(view.opciones).map(([code, state]) => {
      if (state !== "marcada" && state !== "indeterminada") throw new Error("Estado de opción desconocido")
      return { code, label: optionLabel(code), state }
    }),
  }
}

export const simulatedService = {
  examples,
  review: changeReview,
  describeField: fieldReview,
  async run({ exampleId, singlePatient, fieldIds }) {
    const example = examples.find(item => item.id === exampleId)
    if (!singlePatient || !example) throw new Error("Entrada fuera del recorrido sintético")
    const requested = new Set(fieldIds)
    const fields = views[example.view].filter(field => requested.has(field.campo_id))
    if (!requested.size || fields.length !== requested.size) {
      throw new Error("Selección vacía o con variables fuera del piloto")
    }
    await new Promise<void>(resolve => setTimeout(resolve, 300))
    return {
      documents: [{ id: example.documentId, filename: example.filename, pdfUrl: example.pdfUrl }],
      reviewFixture: example.id,
      fields: fields.map(view => {
        const field = presentField(view)
        if (example.id !== "contradiccion") return field
        if (field.row === 367) return {
          ...field, value: null, displayValue: null, clinicalState: "contradictorio", preparationState: "sin_dato",
          reason: "La fixture contiene dos fechas incompatibles para el mismo seguimiento.",
          evidence: contradictionEvidence,
        }
        return { ...field, evidence: field.evidence.map(item => ({ ...item, archivo: example.filename })) }
      }),
    }
  },
} satisfies ExecutionService
