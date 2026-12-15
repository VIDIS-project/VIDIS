export type ResultTone = "positive" | "caution" | "negative" | "neutral"

export function statusTone(status: string | null): ResultTone {
  switch (status) {
    case "respaldado":
    case "validado":
      return "positive"
    case "ambiguo_o_insuficiente":
    case "contradictorio":
    case "pendiente":
      return "caution"
    case "incompatible":
    case "error":
      return "negative"
    default:
      return "neutral"
  }
}

export function variableTone(clinicalState: string | null, preparationState: string): ResultTone {
  const tones = [statusTone(clinicalState), statusTone(preparationState)]
  return (["negative", "caution", "positive"] as const).find(tone => tones.includes(tone)) ?? "neutral"
}
