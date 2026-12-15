import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "../App"
import { createHttpService } from "../execution/http-service"
import { pilotFieldIds } from "../variables/catalog"
import type { SettingsPreferences } from "./service"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function server(vaultAvailable = true) {
  let preferences: SettingsPreferences = {
    inference: { mode: "local", runtime: "ollama", localModel: "ollama-light", provider: "openrouter", apiModel: "api-light" },
    redcap: { url: "" },
  }
  let configured = false
  const requests = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    if (path === "/api/session") return Response.json({ token: "local", expiresIn: 1800 })
    expect(init?.mode).toBe("cors")
    expect(init?.credentials).toBe("omit")
    expect(init?.redirect).toBe("error")
    expect(init?.referrerPolicy).toBe("no-referrer")
    expect(init?.cache).toBe("no-store")
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer local")
    if (path === "/api/presentation?version=1.1") return Response.json({
      version: 1, examples: [], fieldIds: pilotFieldIds, incorporationEnabled: false,
    })
    if (path === "/api/settings/preferences") {
      if (method === "GET") return Response.json(preferences)
      preferences = JSON.parse(String(init?.body))
      return new Response(null, { status: 204 })
    }
    if (path === "/api/settings/ollama") {
      return Response.json({ status: "ready", models: ["clinico:4b", "clinico:8b"], message: "Ollama local disponible." })
    }
    if (path === "/api/settings/credentials") {
      if (vaultAvailable) return Response.json({ redcap: configured, openrouter: false })
      return Response.json({ detail: { message: "El almacén seguro del sistema no está disponible o está bloqueado." } },
        { status: 503 })
    }
    if (path === "/api/settings/credentials/redcap") {
      configured = method === "PUT"
      return Response.json({ configured })
    }
    throw new Error(`Petición fuera del contrato: ${method} ${path}`)
  })
  vi.stubGlobal("fetch", requests)
  return requests
}

async function openSettings() {
  const ui = userEvent.setup()
  await ui.click(screen.getByRole("button", { name: "Ajustes" }))
  const redcap = within(await screen.findByRole("group", { name: "Conexión con REDCap" }))
  return { ui, redcap }
}

test("el modo integrado guarda ajustes y opera credenciales por HTTP sin recuperar el secreto", async () => {
  const requests = server()
  const app = render(<App service={createHttpService()} />)
  const { ui, redcap } = await openSettings()
  await ui.type(redcap.getByLabelText("URL de la API"), "https://redcap-pruebas.invalid/api/")
  await ui.click(screen.getByRole("button", { name: "Guardar ajustes" }))
  await screen.findByText("Preferencias guardadas.")
  const input = redcap.getByLabelText<HTMLInputElement>("Token del proyecto")
  const secret = "synthetic-ui-token"
  await ui.type(input, secret)
  expect(input.type).toBe("password")
  await ui.click(redcap.getByRole("button", { name: "Configurar" }))
  await redcap.findByText("Credencial configurada.")
  expect(input.value).not.toBe(secret)
  const mutations = requests.mock.calls.filter(([url]) => url.endsWith("/credentials/redcap"))
  expect(JSON.parse(String(mutations[0][1]?.body))).toEqual({ action: "configure", secret })
  expect(location.href).not.toContain(secret)
  expect(JSON.stringify(localStorage)).not.toContain(secret)
  expect(JSON.stringify(sessionStorage)).not.toContain(secret)

  app.unmount()
  render(<App service={createHttpService()} />)
  const reopened = await openSettings()
  expect(reopened.redcap.getByLabelText<HTMLInputElement>("URL de la API").value)
    .toBe("https://redcap-pruebas.invalid/api/")
  expect(reopened.redcap.getByLabelText<HTMLInputElement>("Token del proyecto").value).not.toBe(secret)
  await reopened.ui.click(reopened.redcap.getByRole("button", { name: "Eliminar" }))
  await reopened.redcap.findByText("Credencial eliminada.")
})

test("si falla el almacén, la pantalla informa del fallo y permite guardar preferencias", async () => {
  server(false)
  render(<App service={createHttpService()} />)
  const { ui, redcap } = await openSettings()
  await screen.findByText("El almacén seguro del sistema no está disponible o está bloqueado.")
  expect(redcap.queryByRole("button", { name: "Configurar" })).toBeNull()
  await ui.type(redcap.getByLabelText("URL de la API"), "https://redcap-pruebas.invalid/api/")
  await ui.click(screen.getByRole("button", { name: "Guardar ajustes" }))
  await screen.findByText("Preferencias guardadas.")
})

test("Ajustes integrado muestra modelos instalados y permite elegir reglas explícitamente", async () => {
  const requests = server()
  render(<App service={createHttpService()} />)
  const { ui } = await openSettings()
  await screen.findByText("Ollama local disponible.")
  expect(screen.queryByRole("option", { name: /ficticio/i })).toBeNull()
  await ui.selectOptions(screen.getByLabelText("Modelo"), "clinico:8b")
  await ui.click(screen.getByRole("button", { name: "Guardar ajustes" }))
  await screen.findByText("Preferencias guardadas.")
  await ui.selectOptions(screen.getByLabelText("Modalidad"), "rules")
  await ui.click(screen.getByRole("button", { name: "Guardar ajustes" }))
  await screen.findByText("Preferencias guardadas.")
  const writes = requests.mock.calls.filter(([url, init]) => url.endsWith("/preferences") && init?.method === "PUT")
  expect(JSON.parse(String(writes[0][1]?.body)).inference.localModel).toBe("clinico:8b")
  expect(JSON.parse(String(writes[1][1]?.body)).inference.mode).toBe("rules")
})
