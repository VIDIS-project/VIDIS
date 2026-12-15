import type { SettingsCatalog } from "./service"

export const catalog: SettingsCatalog = {
  runtimes: [
    { value: "ollama", label: "Ollama", models: [
      { value: "ollama-light", label: "Modelo ligero (ficticio)" },
      { value: "ollama-general", label: "Modelo general (ficticio)" },
    ] },
    { value: "llama.cpp", label: "llama.cpp", models: [
      { value: "llama-light", label: "Modelo ligero (ficticio)" },
      { value: "llama-general", label: "Modelo general (ficticio)" },
    ] },
  ],
  providers: [
    { value: "openrouter", label: "OpenRouter (experimental)", models: [
      { value: "api-light", label: "Modelo ligero (ficticio)" },
      { value: "api-general", label: "Modelo general (ficticio)" },
    ] },
  ],
}
