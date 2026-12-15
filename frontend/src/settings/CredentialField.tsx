import { useEffect, useId, useRef, useState } from "react"
import { Button } from "../components/ui/button"
import type { CredentialAction } from "./service"

export function CredentialField({ label, configured, message, demoToken, onChange }: {
  label: string
  configured: boolean
  message?: string
  demoToken?: string
  onChange(action: CredentialAction, secret?: string): void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [invalid, setInvalid] = useState(false)
  const [replacing, setReplacing] = useState(false)
  const [visible, setVisible] = useState(false)
  const hintId = useId()
  const editable = !configured || replacing

  useEffect(() => {
    if (input.current) input.current.value = !editable && configured ? "••••••••" : ""
    if (replacing) input.current?.focus()
  }, [configured, editable, replacing])

  function submit(action: "configure" | "replace") {
    const field = input.current
    const secret = field?.value ?? ""
    const valid = demoToken ? secret === demoToken : /^[!-~]{1,512}$/.test(secret)
    if (!valid) {
      if (field) field.value = ""
      field?.focus()
      setVisible(false)
      setInvalid(true)
      return
    }
    if (field) field.value = ""
    setInvalid(false)
    setReplacing(false)
    setVisible(false)
    onChange(action, demoToken ? undefined : secret)
  }

  return (
    <fieldset className="min-w-0">
      <legend className="sr-only">{label}</legend>
      <label className="block text-sm font-medium">
        {label}
        <input ref={input} type={editable && visible ? "text" : "password"} readOnly={!editable} autoComplete="off" maxLength={512} spellCheck={false}
          aria-invalid={invalid} aria-describedby={editable && demoToken ? hintId : undefined}
          onChange={() => { if (invalid) setInvalid(false) }}
          placeholder="Sin credencial" className="mt-1.5 w-full rounded-md border border-border bg-surface-muted px-3 py-2" />
      </label>
      {editable && demoToken && <p id={hintId} className="mt-1 text-sm text-muted">Credencial ficticia de prueba: <code>{demoToken}</code></p>}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="text-sm text-muted">{configured ? (demoToken ? "Configurada (ficticia)" : "Configurada") : "Sin configurar"}</p>
        {editable && <Button variant="ghost" className="min-h-8 px-2" onClick={() => setVisible(value => !value)}>
          {visible ? "Ocultar" : "Mostrar"}
        </Button>}
        {replacing ? <>
          <Button variant="outline" className="min-h-8 px-2"
            onClick={() => submit("replace")}>Guardar sustitución</Button>
          <Button variant="ghost" className="min-h-8 px-2" onClick={() => { setReplacing(false); setInvalid(false); setVisible(false) }}>Cancelar</Button>
        </> : configured ? <>
          <Button variant="ghost" className="min-h-8 px-2"
            onClick={() => setReplacing(true)}>Sustituir</Button>
          <Button variant="ghost" className="min-h-8 px-2" onClick={() => onChange("remove")}>Eliminar</Button>
        </> : <Button variant="outline" className="min-h-8 px-2" onClick={() => submit("configure")}>Configurar</Button>}
      </div>
      {invalid && <p role="alert" className="mt-1 text-sm text-red-800">{demoToken ? <>Escribe la credencial ficticia <code>{demoToken}</code>.</> :
        "Introduce una credencial de hasta 512 caracteres ASCII imprimibles, sin espacios."}</p>}
      {message && <p role="status" className="mt-1 text-sm text-muted">{message}</p>}
    </fieldset>
  )
}
