import { catalog } from "./catalog"
import type { SettingsPreferences, SettingsService } from "./service"

function redcapIsValid(url: string) {
  if (!url) return true
  try {
    const destination = new URL(url)
    return destination.protocol === "https:" &&
      destination.hostname.endsWith(".invalid") &&
      /^\/api\/?$/.test(destination.pathname) &&
      !destination.username && !destination.password && !destination.search && !destination.hash
  } catch {
    return false
  }
}

export function createSimulatedSettings(): SettingsService {
  let saved: SettingsPreferences = {
    inference: { mode: "local", runtime: "ollama", localModel: "ollama-light", provider: "openrouter", apiModel: "api-light" },
    redcap: { url: "" },
  }

  const revisions = { redcap: 0, openrouter: 0 }
  const status = () => ({ redcap: revisions.redcap > 0, openrouter: revisions.openrouter > 0 })
  return {
    catalog,
    simulated: true,
    async loadCredentials() {
      return status()
    },
    async changeCredential(target, action) {
      if ((action === "configure" && revisions[target] > 0) || (action === "replace" && !revisions[target])) {
        throw new Error("Operación de credencial no disponible")
      }
      revisions[target] = action === "remove" ? 0 : revisions[target] + 1
      return status()[target]
    },
    async load() {
      return structuredClone(saved)
    },
    async save({ inference, redcap }) {
      const { mode, runtime, localModel, provider, apiModel } = inference
      const validRuntime = catalog.runtimes.find(option => option.value === runtime)
      const validProvider = catalog.providers.find(option => option.value === provider)
      if ((mode !== "api" && mode !== "local") ||
          !validRuntime?.models.some(model => model.value === localModel) ||
          !validProvider?.models.some(model => model.value === apiModel) ||
          !redcapIsValid(redcap.url.trim())) {
        throw new Error("Preferencias fuera del catálogo simulado")
      }
      saved = {
        inference: { mode, runtime, localModel, provider, apiModel },
        redcap: { url: redcap.url.trim() },
      }
    },
    async checkRedcap(redcap) {
      return redcapIsValid(redcap.url.trim()) && redcap.url && status().redcap ? "configured" : "incomplete"
    },
  }
}
