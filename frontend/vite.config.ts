import { fileURLToPath } from "node:url"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vitest/config"

export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    cors: false,
    proxy: mode === "demo" ? undefined : {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: false },
    },
    fs: {
      allow: [
        fileURLToPath(new URL(".", import.meta.url)),
        fileURLToPath(new URL(mode === "demo" || mode === "test" ? "../tests/fixtures" :
          "../tests/fixtures/onco_309_342_367.json", import.meta.url)),
        fileURLToPath(new URL(mode === "test" ? "../specs" :
          "../specs/variables-prioritarias-redcap.md", import.meta.url)),
      ],
    },
  },
  build: { outDir: mode === "demo" ? "dist-demo" : "dist" },
  test: { environment: "jsdom" },
}))
