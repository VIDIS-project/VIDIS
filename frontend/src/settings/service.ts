export interface SettingOption {
  value: string
  label: string
  disabled?: boolean
}

interface ModelSource extends SettingOption {
  models: readonly SettingOption[]
}

export interface SettingsCatalog {
  runtimes: readonly ModelSource[]
  providers: readonly ModelSource[]
}

export interface SettingsPreferences {
  inference: {
    mode: "local" | "rules" | "api"
    runtime: string
    localModel: string
    provider: string
    apiModel: string
  }
  redcap: {
    url: string
  }
}

export type CredentialTarget = "redcap" | "openrouter"
export type CredentialAction = "configure" | "replace" | "remove"
export type CredentialStatus = Record<CredentialTarget, boolean>

export interface OllamaStatus {
  status: "ready" | "unavailable" | "model_missing" | "unsupported" | "cloud_blocked"
  models: string[]
  message: string
}

export interface SettingsService {
  catalog: SettingsCatalog
  simulated: boolean
  loadOllama?(): Promise<OllamaStatus>
  loadCredentials(): Promise<CredentialStatus>
  changeCredential(target: CredentialTarget, action: CredentialAction, secret?: string): Promise<boolean>
  load(): Promise<SettingsPreferences>
  save(preferences: SettingsPreferences): Promise<void>
  checkRedcap(settings: SettingsPreferences["redcap"]): Promise<"configured" | "incomplete">
}
