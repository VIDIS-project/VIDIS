import { createRoot } from "react-dom/client"
import "@fontsource/inter/latin-400.css"
import "@fontsource/inter/latin-500.css"
import "@fontsource/inter/latin-600.css"
import "@fontsource/inter/latin-700.css"
import { App } from "./App"
import "./styles.css"

async function start() {
  const service = import.meta.env.MODE === "demo"
    ? (await import("./execution/simulated-service")).simulatedService
    : (await import("./execution/http-service")).createHttpService()
  createRoot(document.getElementById("root")!).render(<App service={service} />)
}

void start()
