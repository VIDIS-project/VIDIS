import type { CredentialStatus, OllamaStatus, SettingsPreferences, SettingsService } from "./service"

const preferencesPath = "/api/settings/preferences"
const credentialsPath = "/api/settings/credentials"
const redcapUrls = ["https://redcap-pruebas.invalid/api", "https://redcap-pruebas.invalid/api/"]

function putJson(values: object): RequestInit {
  return { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(values) }
}

export function createHttpSettings(request: (path: string, init?: RequestInit) => Promise<Response>): SettingsService {
  async function loadCredentials(): Promise<CredentialStatus> {
    return (await request(credentialsPath)).json()
  }

  return {
    catalog: { runtimes: [], providers: [] },
    simulated: false,
    loadCredentials,
    async loadOllama(): Promise<OllamaStatus> {
      return (await request("/api/settings/ollama")).json()
    },
    async load(): Promise<SettingsPreferences> {
      return (await request(preferencesPath)).json()
    },
    async save(preferences) {
      await request(preferencesPath, putJson(preferences))
    },
    async changeCredential(target, action, secret) {
      const init = action === "remove" ? { method: "DELETE" } : putJson({ action, secret })
      const response = await request(`${credentialsPath}/${target}`, init)
      const status: { configured: boolean } = await response.json()
      return status.configured
    },
    async checkRedcap({ url }) {
      return redcapUrls.includes(url.trim()) && (await loadCredentials()).redcap ? "configured" : "incomplete"
    },
  }
}
