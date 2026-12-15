import { useEffect, useRef, useState } from "react"
import { Activity, ArrowLeft, ArrowRight, Check, ClipboardList, FileText, ListChecks, LoaderCircle, Settings, X } from "lucide-react"
import { CloseReviewDialog } from "./components/CloseReviewDialog"
import { emptyReview } from "./review/types"
import { httpCommand, isServerReview, type ApplyReview, type ReviewActionResult, type ReviewView } from "./review/presentation"
import type { ReviewUpdate } from "./review/remote-review"
import { ExampleForm } from "./components/ExampleForm"
import { ExecutionResults, ExecutionSummary } from "./components/ExecutionResults"
import { Button } from "./components/ui/button"
import type { ExecutionInput, ExecutionResult, ExecutionService } from "./execution/service"
import { SettingsScreen } from "./settings/SettingsScreen"
import { createSimulatedSettings } from "./settings/simulated-settings"
import type { SettingsService } from "./settings/service"

type Workflow =
  | { stage: "input"; error?: string }
  | { stage: "processing"; message: string }
  | { stage: "results" | "summary"; result: ExecutionResult; review: ReviewView }

const steps = [
  { title: "Documento", icon: FileText },
  { title: "Procesamiento", icon: Activity },
  { title: "Resultados", icon: ListChecks },
  { title: "Resumen", icon: ClipboardList },
]

const headings = {
  input: "Nueva extracción",
  processing: "Procesamiento",
  results: "Resultados de extracción",
  summary: "Resumen de ejecución",
}

export function App({ service, settingsService }: {
  service: ExecutionService
  settingsService?: SettingsService
}) {
  const simulated = !service.connect
  const [defaultSettings] = useState(() => simulated ? createSimulatedSettings() : undefined)
  const settings = settingsService ?? service.settings ?? defaultSettings
  const [examples, setExamples] = useState(simulated ? service.examples : null)
  const [connectionError, setConnectionError] = useState("")
  const [connectionAttempt, setConnectionAttempt] = useState(0)
  const [closing, setClosing] = useState(false)
  const [closeError, setCloseError] = useState(false)
  const running = useRef(false)
  const cancellation = useRef<AbortController | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const [formKey, setFormKey] = useState(0)
  const closingRequest = useRef(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const settingsButton = useRef<HTMLButtonElement>(null)
  const [workflow, setWorkflow] = useState<Workflow>({ stage: "input" })
  const [confirmClose, setConfirmClose] = useState(false)
  const activeResult = useRef<ExecutionResult | undefined>(undefined)
  const reviewGeneration = useRef(0)
  const reviewPending = useRef(false)
  const [pendingField, setPendingField] = useState<string>()
  const [reviewBlocked, setReviewBlocked] = useState(false)
  const [syncError, setSyncError] = useState<string>()
  const { stage } = workflow
  const heading = useRef<HTMLHeadingElement>(null)
  const previousStage = useRef(stage)
  const activeStep = Object.keys(headings).indexOf(stage)

  useEffect(() => {
    if (!settingsOpen && previousStage.current !== stage) heading.current?.focus()
    previousStage.current = stage
  }, [stage, settingsOpen])

  useEffect(() => {
    if (!service.connect) return
    let mounted = true
    service.connect().then(items => {
      if (mounted) setExamples(items)
    }, error => {
      if (mounted) setConnectionError(error instanceof Error ? error.message : "El servidor local no está disponible.")
    })
    return () => { mounted = false }
  }, [service, connectionAttempt])

  useEffect(() => {
    if (!service.leave) return
    const leave = () => service.leave?.()
    const restore = (event: PageTransitionEvent) => { if (event.persisted) window.location.reload() }
    const preventFileNavigation = (event: DragEvent) => {
      if (event.dataTransfer?.types.includes("Files")) event.preventDefault()
    }
    window.addEventListener("pagehide", leave)
    window.addEventListener("pageshow", restore)
    window.addEventListener("dragover", preventFileNavigation)
    window.addEventListener("drop", preventFileNavigation)
    return () => {
      window.removeEventListener("pagehide", leave)
      window.removeEventListener("pageshow", restore)
      window.removeEventListener("dragover", preventFileNavigation)
      window.removeEventListener("drop", preventFileNavigation)
    }
  }, [service])

  function discardResult(error?: string) {
    activeResult.current = undefined
    ++reviewGeneration.current
    reviewPending.current = false
    setPendingField(undefined)
    setReviewBlocked(false)
    setSyncError(undefined)
    setConfirmClose(false)
    setCloseError(false)
    setWorkflow({ stage: "input", error })
  }

  const expiresAt = "result" in workflow ? workflow.result.expiresAt : undefined
  useEffect(() => {
    if (expiresAt === undefined) return
    const expire = () => {
      if (Date.now() < expiresAt) return
      discardResult("La sesión ha caducado. Inicia otra extracción para continuar.")
    }
    const timer = window.setTimeout(expire, Math.max(0, expiresAt - Date.now()))
    document.addEventListener("visibilitychange", expire)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener("visibilitychange", expire)
    }
  }, [expiresAt])

  async function run(input: ExecutionInput) {
    if (running.current) return
    running.current = true
    const controller = new AbortController()
    let published: ExecutionResult | undefined
    cancellation.current = controller
    setWorkflow({ stage: "processing", message: simulated ? "Preparando los resultados del ejemplo…" : "Enviando la solicitud…" })
    try {
      const result = await service.run(input, message => {
        setWorkflow({ stage: "processing", message })
      }, () => {
        const current = published ? activeResult.current === published : cancellation.current === controller
        if (current) discardResult("La sesión ya no está disponible. Inicia otra extracción para continuar.")
      }, simulated ? undefined : controller.signal)
      published = result
      activeResult.current = result
      setWorkflow({ stage: "results", result, review: result.revision?.initial ?? emptyReview })
    } catch (error) {
      if (controller.signal.aborted) {
        setFormKey(key => key + 1)
        const closed = error === controller.signal.reason
        setWorkflow({ stage: "input", error: closed ? undefined : "No se pudo confirmar la cancelación en el servidor local." })
      } else {
        setWorkflow({ stage: "input", error: simulated ? "No se pudo completar la simulación. Vuelve a seleccionar un ejemplo." :
          error instanceof Error ? error.message : "No se pudo completar la extracción." })
      }
    } finally {
      running.current = false
      cancellation.current = null
      setCancelling(false)
    }
  }

  function applySnapshot(result: ExecutionResult, review: ReviewView) {
    setWorkflow(current => "result" in current && current.result === result && review.version >= current.review.version ?
      { ...current, review } : current)
  }

  async function updateReview(result: ExecutionResult, fieldId: string, operation: () => Promise<ReviewUpdate>): Promise<ReviewActionResult> {
    const generation = reviewGeneration.current
    const active = () => activeResult.current === result && reviewGeneration.current === generation
    reviewPending.current = true
    setPendingField(fieldId)
    setSyncError(undefined)
    try {
      const response = await operation()
      if (!active()) return { error: "La revisión de esta vista ya no está disponible." }
      if (response.discard) discardResult(response.error)
      if (response.review) {
        setReviewBlocked(false)
        setCloseError(false)
        applySnapshot(result, response.review)
      }
      if (response.blocked) setReviewBlocked(true)
      if (!response.review || response.error) return { error: response.error ?? "No se pudo actualizar la revisión." }
      return { review: response.review, changed: response.changed }
    } finally {
      if (active()) {
        reviewPending.current = false
        setPendingField(undefined)
      }
    }
  }

  const applyReview: ApplyReview = command => {
    if (workflow.stage !== "results" || activeResult.current !== workflow.result) {
      return { error: "No hay una ejecución para revisar." }
    }
    const { result, review } = workflow
    if (closingRequest.current || reviewPending.current || reviewBlocked) return { error: "Espera a que se actualice la revisión." }
    if (result.revision && isServerReview(review)) {
      const field = result.fields.find(item => item.id === command.fieldId)
      const request = field && httpCommand(command, field, review.version)
      if (!request) return { error: "Introduce un valor para guardar la corrección." }
      const revision = result.revision
      return updateReview(result, command.fieldId, () => revision.submit(request))
    }
    if (!service.review || isServerReview(review)) return { error: "La revisión no está disponible." }
    const response = service.review(result, review, command)
    if ("error" in response) return response
    const changed = response.review !== review
    if (changed) applySnapshot(result, response.review)
    return { ...response, changed }
  }

  async function syncReview() {
    if (!("result" in workflow) || !workflow.result.revision || reviewPending.current || closingRequest.current) return
    const { result } = workflow
    const revision = result.revision!
    const response = await updateReview(result, "", () => revision.refresh())
    if ("error" in response && activeResult.current === result) setSyncError(response.error)
  }

  async function closeExecution() {
    if (closingRequest.current) return
    setConfirmClose(false)
    setCloseError(false)
    ++reviewGeneration.current
    if (service.close) {
      closingRequest.current = true
      setClosing(true)
      try {
        await service.close()
      } catch {
        if (activeResult.current?.revision) setReviewBlocked(true)
        setCloseError(true)
        return
      } finally {
        reviewPending.current = false
        setPendingField(undefined)
        closingRequest.current = false
        setClosing(false)
      }
    }
    discardResult()
  }

  function closeSettings() {
    setSettingsOpen(false)
    settingsButton.current?.focus()
  }

  return (
    <div className={!settingsOpen && stage === "results" ? "relative flex h-dvh flex-col overflow-hidden" : undefined}>
      {confirmClose && <CloseReviewDialog onCancel={() => setConfirmClose(false)} onClose={closeExecution} />}
      <header className="shrink-0 border-b border-border bg-surface">
        <div className="mx-auto flex min-h-18 max-w-[1680px] items-center justify-between px-5 lg:px-8">
          <div className="flex items-center gap-3 text-lg font-semibold tracking-tight">
            <span className="grid size-9 place-items-center rounded-lg bg-primary text-white">
              <Activity aria-hidden="true" className="size-5" />
            </span>
            Extracción clínica
          </div>
          {settings && <Button ref={settingsButton} variant="outline" aria-expanded={settingsOpen}
            aria-controls={settingsOpen ? "settings-screen" : undefined}
            disabled={pendingField !== undefined || closing} onClick={() => settingsOpen ? closeSettings() : setSettingsOpen(true)}><Settings aria-hidden="true" /> Ajustes</Button>}
        </div>
      </header>

      {settingsOpen && settings && <SettingsScreen service={settings} onBack={closeSettings} />}
      <div hidden={settingsOpen} className={settingsOpen ? "hidden" : stage === "results" ? "flex min-h-0 flex-1" :
        "mx-auto grid min-h-[calc(100vh-73px)] max-w-[1440px] md:grid-cols-[210px_minmax(0,1fr)]"}>
        {stage !== "results" && <aside className="border-b border-border bg-surface-muted p-4 md:border-r md:border-b-0 md:px-4 md:py-8">
          <nav aria-label="Etapas de extracción">
            <ol className="grid grid-cols-2 gap-1 md:grid-cols-1">
              {steps.map(({ title, icon: Icon }, index) => (
                <li key={title} aria-current={index === activeStep ? "step" : undefined}
                  className={index === activeStep ?
                    "flex items-center gap-3 rounded-lg bg-primary-soft px-3 py-2.5 text-sm font-semibold text-primary" :
                    "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-muted"}>
                  <Icon aria-hidden="true" className="size-4 shrink-0" />
                  <span>{title}</span>
                  {index < activeStep && <><Check aria-hidden="true" className="ml-auto size-4 text-primary" /><span className="sr-only">Completado</span></>}
                </li>
              ))}
            </ol>
          </nav>
        </aside>}

        <main className={stage === "results" ? "flex min-h-0 min-w-0 flex-1 flex-col p-3 lg:px-6" : "min-w-0 px-5 py-6 sm:px-8 lg:px-10 lg:py-7"}>
          <div className={stage === "results" ? "flex min-h-0 flex-1 flex-col" : "mx-auto w-full max-w-[920px]"}>
            <div className="mb-3 flex shrink-0 flex-wrap items-center justify-between gap-2">
              <div>
                <h1 ref={heading} tabIndex={-1} className="text-2xl leading-tight font-semibold tracking-tight sm:text-3xl">{stage === "processing" && simulated ? "Procesamiento simulado" : headings[stage]}</h1>
                {stage === "input" && simulated && <p className="mt-1.5 text-sm text-muted">Demostración con documentos sintéticos.</p>}
              </div>
              {"result" in workflow && <div className="flex flex-wrap gap-2">
                <Button variant="ghost" disabled={closing} onClick={() => (!closeError && (workflow.review.decisions.length || reviewPending.current)) ? setConfirmClose(true) : closeExecution()}><X aria-hidden="true" /> Cerrar ejecución</Button>
                {workflow.stage === "results" && !closeError && <Button variant="outline" disabled={pendingField !== undefined || closing || reviewBlocked} onClick={() => setWorkflow({ ...workflow, stage: "summary" })}>
                  Ver resumen <ArrowRight aria-hidden="true" />
                </Button>}
              </div>}
            </div>

            {"result" in workflow && closeError && <p role="alert" className="mb-3 text-sm text-red-800">
              No se pudo confirmar el cierre. Actualiza la revisión o vuelve a intentar el cierre.
            </p>}
            {"result" in workflow && reviewBlocked && <div className="mb-2 flex shrink-0 flex-wrap items-center gap-2 text-sm" role="status">
              <span>{syncError ?? "Actualiza la revisión para confirmar su estado."}</span>
              <Button variant="outline" disabled={pendingField !== undefined || closing} onClick={syncReview}>Actualizar revisión</Button>
            </div>}
            {workflow.stage === "input" && (
              <>
                {workflow.error && <p role="alert" className="mb-3 text-sm text-red-800">{workflow.error}</p>}
                {!examples && (connectionError ? <div className="app-panel space-y-3 p-5">
                    <p role="alert">{connectionError}</p>
                    <Button variant="outline" onClick={() => {
                      setConnectionError("")
                      setConnectionAttempt(attempt => attempt + 1)
                    }}>Reintentar conexión</Button>
                  </div> : <p role="status">Conectando con el servidor local…</p>)}
              </>
            )}
            {examples && (stage === "input" || stage === "processing") &&
              <div hidden={stage === "processing"}>
                <ExampleForm key={formKey} examples={examples} simulated={simulated} catalog={service.catalog?.()} onRun={run} />
              </div>}
            {workflow.stage === "processing" && (
              <div className="app-panel flex flex-wrap items-center justify-between gap-3 p-6">
                <div role="status" className="flex items-center gap-3">
                  <LoaderCircle aria-hidden="true" className="size-5 animate-spin text-primary motion-reduce:animate-none" />
                  <span>{cancelling ? "Cancelando la extracción…" : workflow.message}</span>
                </div>
                {!simulated && <Button variant="outline" disabled={cancelling} onClick={() => {
                  setCancelling(true)
                  cancellation.current?.abort()
                }}>Cancelar extracción</Button>}
              </div>
            )}
            {!simulated && stage === "results" && !closing && !closeError && <p className="mb-2 shrink-0 text-sm text-muted">
              Revisión local · Incorporación deshabilitada.
            </p>}
            {"result" in workflow && !closing && !closeError && <div hidden={stage !== "results"}
              className={stage === "results" ? "flex min-h-0 flex-1 flex-col" : "hidden"}>
              <ExecutionResults result={workflow.result} review={workflow.review} describeField={service.describeField}
                onReview={applyReview} pendingField={pendingField} actionsBlocked={closing || reviewBlocked} />
            </div>}
            {workflow.stage === "summary" && !closing && !closeError && (
              <>
                {!reviewBlocked && <ExecutionSummary result={workflow.result} review={workflow.review}
                  describeField={service.describeField} onRefresh={syncReview} />}
                <div className="mt-5">
                  <Button variant="outline" onClick={() => setWorkflow({ ...workflow, stage: "results" })}><ArrowLeft aria-hidden="true" /> Volver a resultados</Button>
                </div>
              </>
            )}
          </div>
        </main>
      </div>
    </div>
  )
}
