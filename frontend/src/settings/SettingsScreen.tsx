import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowLeft } from "lucide-react"
import { Button } from "../components/ui/button"
import { CredentialField } from "./CredentialField"
import type { CredentialAction, CredentialStatus, CredentialTarget, OllamaStatus, SettingOption, SettingsPreferences, SettingsService } from "./service"

function SelectField({ label, value, options, onChange }: {
  label: string
  value: string
  options: readonly SettingOption[]
  onChange: (value: string) => void
}) {
  return (
    <label className="block min-w-0 text-sm font-medium">
      {label}
      <select value={value} onChange={event => onChange(event.target.value)}
        className="mt-1.5 w-full rounded-md border border-border bg-surface-muted px-3 py-2 font-normal">
        {options.map(option => <option key={option.value} value={option.value} disabled={option.disabled}>{option.label}</option>)}
      </select>
    </label>
  )
}

function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback
}

const localModes = [
  { value: "rules", label: "Reglas" },
  { value: "local", label: "Ollama local" },
  { value: "api", label: "Por API (deshabilitada)", disabled: true },
]
const modes = [{ value: "local", label: "Local" }, { value: "api", label: "Por API" }]
export function SettingsScreen({ service, onBack }: { service: SettingsService; onBack: () => void }) {
  const title = useRef<HTMLHeadingElement>(null)
  const [draft, setDraft] = useState<SettingsPreferences>()
  const [ollama, setOllama] = useState<OllamaStatus>()
  const [ollamaAttempt, setOllamaAttempt] = useState(0)
  const [saveMessage, setSaveMessage] = useState<string>()
  const [connectionMessage, setConnectionMessage] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [credentials, setCredentials] = useState<CredentialStatus>()
  const [credentialError, setCredentialError] = useState<string>()
  const [credentialAttempt, setCredentialAttempt] = useState(0)
  const [credentialMessage, setCredentialMessage] = useState<{ target: CredentialTarget; text: string }>()

  useEffect(() => {
    title.current?.focus()
    let active = true
    service.load().then(preferences => {
      if (active) setDraft(preferences)
    }, error => {
      if (active) setSaveMessage(errorMessage(error, "No se pudieron cargar los ajustes."))
    })
    return () => { active = false }
  }, [service])

  useEffect(() => {
    let active = true
    service.loadCredentials().then(status => {
      if (active) setCredentials(status)
    }, error => {
      if (active) setCredentialError(errorMessage(error, "No se pudo consultar el almacén seguro."))
    })
    return () => { active = false }
  }, [service, credentialAttempt])

  useEffect(() => {
    if (!service.loadOllama) return
    let active = true
    service.loadOllama().then(status => {
      if (active) setOllama(status)
    }, error => {
      if (active) setOllama({
        status: "unavailable", models: [],
        message: errorMessage(error, "No se pudo consultar Ollama local."),
      })
    })
    return () => { active = false }
  }, [service, ollamaAttempt])

  function updateInference(inference: SettingsPreferences["inference"]) {
    setDraft(current => current && { ...current, inference })
    setSaveMessage(undefined)
  }

  function updateRedcap(redcap: SettingsPreferences["redcap"]) {
    setDraft(current => current && { ...current, redcap })
    setConnectionMessage(undefined)
    setSaveMessage(undefined)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft || busy) return
    setBusy(true)
    try {
      await service.save(draft)
      setOllamaAttempt(value => value + 1)
      setSaveMessage(service.simulated ?
        "Guardado simulado. Los ajustes se conservan hasta recargar la aplicación." : "Preferencias guardadas.")
    } catch (error) {
      setSaveMessage(service.simulated ? "Usa una URL ficticia HTTPS con dominio .invalid y ruta /api si configuras REDCap." :
        errorMessage(error, "No se pudieron guardar las preferencias."))
    } finally {
      setBusy(false)
    }
  }

  async function checkRedcap() {
    if (!draft || busy) return
    setBusy(true)
    try {
      const result = await service.checkRedcap(draft.redcap)
      if (service.simulated) {
        setConnectionMessage(result === "configured" ?
          "Comprobación simulada correcta. Sin conexión externa." :
          "Indica una URL ficticia y configura el token para simular la conexión.")
      } else {
        setConnectionMessage(result === "configured" ? "Configuración local completa. Conexión externa deshabilitada." :
          "Indica el destino sintético permitido y configura el token.")
      }
    } catch (error) {
      setConnectionMessage(service.simulated ? "No se pudo completar la comprobación simulada." :
        errorMessage(error, "No se pudo comprobar la configuración."))
    } finally {
      setBusy(false)
    }
  }

  async function changeCredential(target: CredentialTarget, action: CredentialAction, secret?: string) {
    if (busy) return
    setBusy(true)
    if (target === "redcap") setConnectionMessage(undefined)
    try {
      const configured = await service.changeCredential(target, action, secret)
      setCredentials(current => current && { ...current, [target]: configured })
      const states = { configure: "configurada", replace: "sustituida", remove: "eliminada" }
      setCredentialMessage({ target, text: `Credencial ${service.simulated ? "ficticia " : ""}${states[action]}.` })
    } catch (error) {
      setCredentialMessage({ target, text: service.simulated ? "No se pudo completar la operación simulada." :
        errorMessage(error, "No se pudo completar la operación de credencial.") })
    } finally {
      setBusy(false)
    }
  }

  const inference = draft?.inference
  const runtime = service.catalog.runtimes.find(option => option.value === inference?.runtime)
  const provider = service.catalog.providers.find(option => option.value === inference?.provider)

  const installed = ollama?.models ?? []
  const installedOptions = [
    { value: "", label: "Selecciona un modelo" },
    ...installed.map(model => ({ value: model, label: model })),
  ]
  if (inference?.localModel && !installed.includes(inference.localModel)) {
    installedOptions.push({ value: inference.localModel, label: `${inference.localModel} (no disponible)` })
  }

  return (
    <main id="settings-screen" className="mx-auto w-full max-w-[920px] px-5 py-6 sm:px-8 sm:py-8">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 ref={title} tabIndex={-1} className="text-2xl leading-tight font-semibold tracking-tight sm:text-3xl">Ajustes</h1>
          <p className="mt-1.5 text-sm text-muted">{service.simulated ? "Modo simulado con valores ficticios." :
            "Selecciona el motor que se usará en la próxima extracción."}</p>
        </div>
        <Button variant="ghost" onClick={onBack}><ArrowLeft aria-hidden="true" /> Volver a la extracción</Button>
      </div>
      {credentialError && <div className="mb-4 flex flex-wrap items-center gap-3">
        <p role="status" className="text-sm text-muted">{credentialError}</p>
        <Button variant="outline" onClick={() => {
          setCredentialError(undefined)
          setCredentialAttempt(value => value + 1)
        }}>Reintentar almacén</Button>
      </div>}
      {draft && inference ? (
        <form className="space-y-4" onSubmit={save}>
          <div className="app-panel px-5 pb-5 sm:px-6">
            <fieldset disabled={!!busy}>
              <legend className="pt-5 text-lg font-semibold">Inteligencia artificial</legend>
              {service.simulated ? <>
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                <SelectField label="Modalidad" options={modes} value={inference.mode}
                  onChange={mode => updateInference({ ...inference, mode: mode === "api" ? "api" : "local" })} />
                {inference.mode === "local" ? <>
                  <SelectField label="Motor de inferencia" options={service.catalog.runtimes} value={inference.runtime}
                    onChange={value => {
                      const option = service.catalog.runtimes.find(item => item.value === value)
                      if (option) updateInference({ ...inference, runtime: value, localModel: option.models[0]?.value ?? "" })
                    }} />
                  <SelectField label="Modelo" options={runtime?.models ?? []} value={inference.localModel}
                    onChange={localModel => updateInference({ ...inference, localModel })} />
                </> : <>
                  <SelectField label="Proveedor" options={service.catalog.providers} value={inference.provider}
                    onChange={value => {
                      const option = service.catalog.providers.find(item => item.value === value)
                      if (option) updateInference({ ...inference, provider: value, apiModel: option.models[0]?.value ?? "" })
                    }} />
                  <SelectField label="Modelo" options={provider?.models ?? []} value={inference.apiModel}
                    onChange={apiModel => updateInference({ ...inference, apiModel })} />
                </>}
              </div>
              {inference.mode === "api" && credentials && <div className="mt-4">
                <CredentialField label="Clave API de OpenRouter" demoToken={service.simulated ? "openrouter-demo" : undefined} configured={credentials.openrouter}
                  message={credentialMessage?.target === "openrouter" ? credentialMessage.text : undefined}
                  onChange={(action, secret) => changeCredential("openrouter", action, secret)} />
              </div>}
              {inference.mode === "api" && <p className="mt-3 text-sm leading-relaxed text-muted">
                El envío de documentación clínica permanece bloqueado. Cualquier uso externo requiere autorización expresa y ZDR estricto, con exclusión de Safety Retention.
              </p>}
              </> : <>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <SelectField label="Modalidad" options={localModes} value={inference.mode}
                    onChange={mode => updateInference({
                      ...inference, mode: mode === "rules" ? "rules" : "local", runtime: "ollama",
                      localModel: inference.runtime === "ollama" ? inference.localModel : "",
                    })} />
                  {inference.mode === "local" && <>
                    <SelectField label="Modelo" options={installedOptions} value={inference.localModel}
                      onChange={localModel => updateInference({ ...inference, runtime: "ollama", localModel })} />
                  </>}
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <p role="status" className="text-sm text-muted">{ollama?.message ?? "Consultando Ollama…"}</p>
                  <Button variant="outline" onClick={() => setOllamaAttempt(value => value + 1)}>Actualizar modelos</Button>
                </div>
                {ollama?.status === "ready" && installed.length === 0 &&
                  <p className="mt-2 text-sm text-muted">Ollama no tiene modelos locales instalados.</p>}
                <p className="mt-2 text-sm text-muted">API externa y otros runtimes deshabilitados.</p>
              </>}

            </fieldset>
          </div>
          <div className="app-panel px-5 pb-5 sm:px-6">
            <fieldset disabled={!!busy}>
              <legend className="pt-5 text-lg font-semibold">Conexión con REDCap</legend>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label className="block min-w-0 text-sm font-medium">
                  URL de la API
                  <input type="url" value={draft.redcap.url} placeholder="https://redcap-pruebas.invalid/api/"
                    onChange={event => updateRedcap({ url: event.target.value })}
                    className="mt-1.5 w-full rounded-md border border-border bg-surface-muted px-3 py-2 font-normal" />
                </label>
                {credentials && <CredentialField label="Token del proyecto" demoToken={service.simulated ? "token-demo" : undefined} configured={credentials.redcap}
                  message={credentialMessage?.target === "redcap" ? credentialMessage.text : undefined}
                  onChange={(action, secret) => changeCredential("redcap", action, secret)} />}
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-3">
                <Button variant="outline" onClick={checkRedcap} disabled={!credentials}>
                  {service.simulated ? "Comprobar conexión" : "Comprobar configuración"}
                </Button>
                {connectionMessage && <p role="status" className="text-sm text-muted">{connectionMessage}</p>}
              </div>
            </fieldset>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-3">
            <p className="mr-auto text-sm text-muted">Configurar, sustituir y eliminar credenciales se aplica al momento. «Guardar ajustes» guarda las preferencias.</p>
            {saveMessage && <p role="status" className="text-sm text-muted">{saveMessage}</p>}
            <Button type="submit" disabled={!!busy}>Guardar ajustes</Button>
          </div>
        </form>
      ) : <p role="status" className="text-sm text-muted">{saveMessage ?? "Cargando ajustes…"}</p>}
    </main>
  )
}
