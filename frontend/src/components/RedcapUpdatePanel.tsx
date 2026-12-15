import { useEffect, useRef, useState } from "react"
import { Button } from "./ui/button"
import type { RedcapAvailability, RedcapContext, RedcapOperation, RedcapOperationKind, RedcapState, RedcapUpdate } from "../execution/redcap-update"
import { ReviewApiError } from "../review/remote-review"

const contextLabels = { identity: "Identidad sintética", record: "Registro", event: "Evento", instrument: "Instrumento repetible", instance: "Instancia de repetición" }
const states: Record<RedcapState, string> = {
  no_autorizada: "Actualización no autorizada",
  bloqueada: "Actualización bloqueada",
  sin_cambios: "Sin cambios",
  pendiente_confirmacion: "Pendiente de confirmación",
  enviada_pendiente_verificacion: "Enviada · pendiente de verificación",
  verificada: "Actualización verificada",
  discrepancia: "Discrepancia en la verificación",
  resultado_incierto: "Resultado incierto",
  fallida: "Actualización fallida",
}
const creationStates: Partial<Record<RedcapState, string>> = {
  no_autorizada: "Alta no autorizada", bloqueada: "Alta bloqueada", verificada: "Alta verificada", fallida: "Alta fallida",
}
const operationLabel = (operation: RedcapOperation) =>
  (operation.operation === "alta" ? creationStates[operation.state] : undefined) ?? states[operation.state]

const kinds = { igual: "Igual", relleno: "Nuevo valor", conflicto: "Conflicto", desconocido: "Desconocido" }
const retainedStates = new Set<RedcapState>([
  "enviada_pendiente_verificacion", "resultado_incierto", "verificada", "discrepancia", "fallida",
])
const reasons: Record<string, string> = {
  pending: "Pendiente", rejected: "Rechazado", empty: "Vacío confirmado", excluida: "Excluido",
  pendiente: "Regla pendiente", indeterminada: "Opción sin determinar",
}

export function RedcapUpdatePanel({ service, version, onRefresh }: {
  service: RedcapUpdate; version: number; onRefresh: () => void
}) {
  const life = useRef<AbortController | null>(null)
  const pending = useRef(false)
  const [available, setAvailable] = useState<RedcapAvailability>()
  const [mode, setMode] = useState<RedcapOperationKind | "">("")
  const [context, setContext] = useState<RedcapContext>({})
  const [identity, setIdentity] = useState(false)
  const [operation, setOperation] = useState<RedcapOperation>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [lost, setLost] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const [replacements, setReplacements] = useState<string[]>([])

  useEffect(() => {
    const controller = new AbortController()
    life.current = controller
    setAvailable(undefined)
    setOperation(undefined)
    setError("")
    setLost(false)
    setBusy(false)
    pending.current = false
    service.status(controller.signal).then(status => {
      if (!controller.signal.aborted) setAvailable(status)
    }, () => {
      if (!controller.signal.aborted) setError("No se pudo consultar la disponibilidad REDCap.")
    })
    return () => controller.abort()
  }, [service, version])

  function show(next: RedcapOperation | undefined) {
    setOperation(next)
    setAccepted(false)
    setReplacements([])
  }

  async function act(run: (signal: AbortSignal) => Promise<RedcapOperation>, confirming = false) {
    const signal = life.current?.signal
    if (!signal || signal.aborted || pending.current) return
    pending.current = true
    setBusy(true)
    setError("")
    try {
      const result = await run(signal)
      if (!signal.aborted) {
        show(result)
        setLost(false)
        if (result.id && (result.checking || retainedStates.has(result.state))) {
          setAvailable(current => current && {
            ...current, operations: [...current.operations.filter(item => item.id !== result.id), result],
          })
        }
      }
    } catch (failure) {
      if (!signal.aborted) {
        if (failure instanceof ReviewApiError && failure.code === "review_version_conflict") onRefresh()
        if (confirming && !(failure instanceof ReviewApiError && [401, 404, 409, 422].includes(failure.status))) {
          setLost(true)
          setError("Se perdió la respuesta de confirmación. Consulta el resultado antes de continuar.")
        } else {
          setError(failure instanceof Error ? failure.message : "La operación REDCap no se pudo completar.")
        }
      }
    } finally {
      if (!signal.aborted) {
        pending.current = false
        setBusy(false)
      }
    }
  }

  const conflicts = operation?.diff.filter(item => item.kind === "conflicto") ?? []
  const canConfirm = operation?.state === "pendiente_confirmacion" && operation.reviewVersion === version &&
    !operation.checking && !lost && available?.available && available.version === version
  const mustQuery = lost || operation?.checking || operation?.state === "enviada_pendiente_verificacion"
  const id = operation?.id
  const prior = available?.operations.filter(item => item.id !== id) ?? []
  const selectedMode = mode === "alta" && available?.creation ? "alta" : available?.updateAvailable ? "actualizacion" : ""
  const creating = selectedMode === "alta"
  const creation = available?.creation
  const fields: RedcapAvailability["contextFields"] = creating
    ? [{ key: "identity", required: true }, ...(creation?.idStrategy === "explicit"
      ? [{ key: "record" as const, required: true }] : [])]
    : available?.contextFields ?? []
  const showingCreation = operation?.operation === "alta"

  return <section aria-label="Incorporación REDCap" className="mt-4 border-t border-border pt-4 text-sm">
    <h3 className="font-semibold">Incorporación REDCap</h3>
    {error && <p role="alert" className="mt-2 text-destructive">{error}</p>}
    {!available && !error && <p role="status" className="mt-2 text-muted">Consultando disponibilidad…</p>}
    {available && <>
      {!available.available && <p className="mt-2 text-muted">{available.message}</p>}
      {available.available && available.version !== version && <Button className="mt-2" variant="outline" onClick={onRefresh}>Actualizar revisión</Button>}
      {prior.length > 0 && <ul aria-label="Operaciones REDCap de esta ejecución" className="mt-2 space-y-1">
        {prior.map(item => <li key={item.id}>
          <Button variant="outline" disabled={busy || mustQuery} onClick={() => item.id &&
            void act(signal => service.operation(item.id!, signal))}>
            {item.recordId ?? item.context?.record ?? (item.operation === "alta" ? "Alta" : "Actualización")} · {operationLabel(item)} · Revisión {item.reviewVersion}
          </Button>
        </li>)}
      </ul>}
      {available.available && available.version === version && <form className="mt-2" onSubmit={event => {
        event.preventDefault()
        if (!selectedMode || pending.current || mustQuery) return
        show(undefined)
        const destinationContext = creating && creation?.event ? { ...context, event: creation.event } : context
        void act(signal => service.preview({
          expectedVersion: version, context: destinationContext, identityConfirmed: identity, operation: selectedMode,
        }, signal))
      }}>
        <p className="mb-2 text-muted">Proyecto sintético · {available.destination}</p>
        <fieldset disabled={busy || mustQuery} className="space-y-2">
          {creation && <label className="grid gap-1">
            Operación REDCap
            <select className="rounded-md border border-border bg-background px-2 py-1" value={selectedMode}
              onChange={event => {
                setMode(event.target.value === "alta" ? "alta" : "actualizacion")
                setContext({})
                setIdentity(false)
                show(undefined)
                setError("")
              }}>
              {!available.updateAvailable && <option value="" disabled>Seleccionar operación</option>}
              {available.updateAvailable && <option value="actualizacion">Actualizar registro existente</option>}
              <option value="alta">Dar de alta un registro</option>
            </select>
          </label>}
          {selectedMode && <>
            {creating && creation?.event && <p className="text-muted">Evento · {creation.event}</p>}
            {creating && creation?.idStrategy === "auto" && <p className="text-muted">Identificador asignado por el destino</p>}
            <div className="grid gap-2 sm:grid-cols-2">
              {fields.map(({ key, required }) => <label key={key} className="grid gap-1">
                {contextLabels[key]}
                <input required={required} maxLength={256} value={context[key] ?? ""}
                  className="rounded-md border border-border bg-background px-2 py-1" onChange={event => {
                    const value = event.target.value
                    const next = { ...context }
                    if (value) next[key] = value
                    else delete next[key]
                    setContext(next)
                    setIdentity(false)
                    show(undefined)
                  }} />
              </label>)}
            </div>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1 accent-primary" required checked={identity}
                onChange={event => { setIdentity(event.target.checked); show(undefined) }} />
              <span>He verificado el destino, la identidad y el contexto del registro.</span>
            </label>
            <Button type="submit">{creating ? "Preparar alta" : "Preparar diferencias"}</Button>
          </>}
        </fieldset>
      </form>}
    </>}
    {operation && <div className="mt-3 space-y-2">
      <p role="status" className="font-medium">{operation.checking ? "Releyendo antes del envío" : operationLabel(operation)}
        {operation.context && <span className="ml-2 font-normal text-muted">{Object.values(operation.context).join(" · ")}</span>}
      </p>
      {operation.message && <p className="text-muted">{operation.message}</p>}
      {showingCreation && operation.recordId && <p>Identificador definitivo · {operation.recordId}</p>}
      {showingCreation && operation.payload && <div className="overflow-x-auto">
        <p className="text-muted">Proyecto sintético · {operation.destination} · Revisión {operation.reviewVersion}</p>
        <table aria-label="Valores del alta REDCap" className="w-full text-left">
          <thead className="border-b border-border"><tr>
            <th scope="col" className="p-1.5">Columna</th>
            <th scope="col" className="p-1.5">Valor</th>
          </tr></thead>
          <tbody className="divide-y divide-border">{Object.entries(operation.payload).map(([column, value]) => <tr key={column}>
            <th scope="row" className="p-1.5 font-medium">{column}</th>
            <td className="p-1.5 whitespace-pre-wrap">{value}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {!showingCreation && operation.diff.length > 0 && <div className="overflow-x-auto">
        <table aria-label="Diferencias REDCap" className="w-full text-left">
          <thead className="border-b border-border"><tr>{["Campo", "Anterior", "Propuesto", "Diferencia"].map(label =>
            <th key={label} scope="col" className="p-1.5">{label}</th>)}</tr></thead>
          <tbody className="divide-y divide-border">{operation.diff.map(item => <tr key={item.column}>
            <th scope="row" className="p-1.5 font-medium">{item.column}</th>
            <td className="p-1.5 whitespace-pre-wrap">{item.kind === "desconocido" ? "Desconocido" : item.previous ?? "Vacío"}</td>
            <td className="p-1.5 whitespace-pre-wrap">{item.proposed}</td>
            <td className="p-1.5">{kinds[item.kind]}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {operation.exclusions.length > 0 && <details>
        <summary className="w-fit cursor-pointer font-medium">Exclusiones</summary>
        <ul className="mt-1 text-muted">{operation.exclusions.map(item => <li key={JSON.stringify([item.fieldId, item.optionCode])}>
          {item.fieldId}{item.optionCode && ` · ${item.optionCode}`} · {reasons[item.reason] ?? item.reason}
        </li>)}</ul>
      </details>}
      {operation.observations.length > 0 && <ul aria-label="Valores verificados" className="text-muted">
        {operation.observations.map(item => <li key={item.column}>{item.column} · {
          item.matches === null ? "Desconocido" : item.value ?? "Vacío"
        } · {item.matches === true ? "Coincide" : item.matches === false ? "Difiere" : "Sin verificar"}</li>)}
      </ul>}
      {canConfirm && <fieldset className="space-y-1.5" disabled={busy}>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="accent-primary" checked={accepted}
            onChange={event => setAccepted(event.target.checked)} />
          {showingCreation ? "Confirmo el alta con los valores mostrados" : "Confirmo los cambios mostrados"}
        </label>
        {conflicts.map(item => <label className="flex items-center gap-2" key={item.column}>
          <input type="checkbox" className="accent-primary" checked={replacements.includes(item.column)}
            onChange={event => setReplacements(event.target.checked
              ? [...replacements, item.column] : replacements.filter(column => column !== item.column))} />
          Autorizo sustituir {item.column}
        </label>)}
        <Button type="button" disabled={!accepted || replacements.length !== conflicts.length || busy}
          onClick={() => id && operation.version !== null &&
            void act(signal => service.confirm(id, operation.version!, replacements, signal), true)}>
          {showingCreation ? "Confirmar alta" : "Confirmar actualización"}
        </Button>
      </fieldset>}
      {id && mustQuery && <Button variant="outline" disabled={busy}
        onClick={() => void act(signal => service.operation(id, signal))}>Consultar resultado</Button>}
      {id && operation.state === "resultado_incierto" && !lost && <Button variant="outline" disabled={busy}
        onClick={() => void act(signal => service.reconcile(id, signal))}>Reconciliar por lectura</Button>}
    </div>}
  </section>
}
