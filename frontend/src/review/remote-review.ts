import type { ReviewCommand, ReviewOperation, ReviewSnapshot } from "./contract"

export type ReviewUpdate =
  | { review: ReviewSnapshot; changed: boolean; error?: string; blocked?: never; discard?: never }
  | { error: string; blocked?: boolean; discard?: boolean; review?: never; changed?: never }

export interface RemoteReview {
  initial: ReviewSnapshot
  submit(command: ReviewCommand): Promise<ReviewUpdate>
  refresh(): Promise<ReviewUpdate>
}

export class ReviewApiError extends Error {
  constructor(readonly status: number, message: string, readonly code?: string) {
    super(message)
  }
}

const busy = { error: "Hay una operación de revisión en curso." }
const unavailable = { error: "La revisión de esta ejecución ya no está disponible." }
const conflict = "La revisión ha cambiado. Comprueba el estado actualizado antes de volver a guardar."
const unknown = "Se perdió la confirmación del servidor. Comprueba el estado actualizado antes de volver a guardar."
const syncRequired = { error: "No se pudo actualizar la revisión. Vuelve a consultar su estado.", blocked: true }

export function createRemoteReview(
  initial: ReviewSnapshot,
  request: (command?: ReviewCommand) => Promise<Response>,
  generation: () => number | undefined,
  onExpired: () => void,
): RemoteReview {
  let latest = initial.version
  let pending = false
  let needsRefresh = false
  let discarded = false

  function confirm(review: ReviewSnapshot) {
    if (review.schemaVersion !== initial.schemaVersion || review.executionId !== initial.executionId || !Number.isSafeInteger(review.version) ||
      review.version < latest || review.reviewedSet.executionId !== review.executionId ||
      review.reviewedSet.reviewVersion !== review.version ||
      review.reviewedSet.schemaVersion !== initial.reviewedSet.schemaVersion ||
      review.reviewedSet.base.preparationVersion !== initial.reviewedSet.base.preparationVersion) {
      throw new Error("Instantánea de revisión fuera de la vista vigente")
    }
    latest = review.version
    needsRefresh = false
    return review
  }

  function terminal(error: unknown): ReviewUpdate | undefined {
    if (!(error instanceof ReviewApiError)) return
    if (error.status !== 401 && error.status !== 404) return
    discarded = true
    if (error.status === 401) onExpired()
    return { ...unavailable, discard: true }
  }

  async function operate(command?: ReviewCommand): Promise<ReviewUpdate> {
    const started = generation()
    if (started === undefined || discarded) return unavailable
    if (pending) return busy
    if (command && needsRefresh) return syncRequired
    const active = () => generation() === started
    pending = true

    async function read(error?: string): Promise<ReviewUpdate> {
      try {
        const review: ReviewSnapshot = await (await request()).json()
        return active() ? { review: confirm(review), changed: false, error } : unavailable
      } catch (failure) {
        if (!active()) return unavailable
        needsRefresh = true
        return terminal(failure) ?? syncRequired
      }
    }

    try {
      if (!command) return await read()
      try {
        const operation: ReviewOperation = await (await request(command)).json()
        if (typeof operation.changed !== "boolean") throw new Error("Operación de revisión incompleta")
        return active() ? { review: confirm(operation.review), changed: operation.changed } : unavailable
      } catch (error) {
        if (!active()) return unavailable
        const expired = terminal(error)
        if (expired) return expired
        if (error instanceof ReviewApiError) {
          if (error.status === 409 && error.code === "review_version_conflict") return await read(conflict)
          if (error.status === 422) return { error: error.code === "invalid_review_value" ? error.message :
            "No se pudo aplicar la decisión. Comprueba el campo y el valor." }
          if (error.status === 409) return { error: "La revisión aún no está disponible en el servidor." }
          if (error.status < 500) return { error: "El servidor local rechazó la operación de revisión." }
        }
        // Un fallo de transporte o del servidor puede ocurrir después de guardar.
        return await read(unknown)
      }
    } finally {
      if (!active()) needsRefresh = true
      pending = false
    }
  }

  return { initial, submit: operate, refresh: () => operate() }
}
