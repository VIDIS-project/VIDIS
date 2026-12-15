import type { Evidence } from "../execution/service"

export interface IncorporationRule {
  mode: "propose" | "exclude"
  requires?: { fieldId: string; value: number }
}

export const incorporationFixtures: Record<string, Record<string, IncorporationRule | undefined>> = {
  // Conditions of the demo only. They are not study rules or branching logic.
  seguimiento: {
    tipo_tumor1: { mode: "propose" },
    tipo_de_tratamiento1: { mode: "exclude" },
    fecha_ultimo_seguimiento_l: { mode: "propose", requires: { fieldId: "tipo_tumor1", value: 1 } },
  },
}

export const contradictionFilename = "contradiccion-sintetica.pdf"
export const contradictionEvidence: readonly Evidence[] = [
  {
    documento_id: "D1", archivo: contradictionFilename, pagina: 1, bloque_id: "B3",
    fragmento: "El último seguimiento de la primera línea fue el 12/05/2024.",
  },
  {
    documento_id: "D1", archivo: contradictionFilename, pagina: 1, bloque_id: "B4",
    fragmento: "El último seguimiento de la primera línea fue el 20/05/2024.",
  },
]
