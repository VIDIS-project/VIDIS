import { expect, test } from "vitest"
import { createSimulatedSettings } from "./simulated-settings"

test("solo guarda destinos ficticios sin credenciales y aísla las sesiones", async () => {
  const service = createSimulatedSettings()
  const preferences = await service.load()
  const url = "https://redcap-pruebas.invalid/api/"
  preferences.redcap = { url }
  await service.save(preferences)
  await service.changeCredential("redcap", "configure")
  expect(await service.checkRedcap(preferences.redcap)).toBe("configured")

  preferences.redcap.url = "https://redcap-pruebas.invalid/api/?token=ficticio"
  await expect(service.save(preferences)).rejects.toThrow()
  expect(await service.checkRedcap(preferences.redcap)).toBe("incomplete")
  expect((await service.load()).redcap).toEqual({ url })

  preferences.redcap.url = url
  preferences.inference.runtime = "llama.cpp"
  await expect(service.save(preferences)).rejects.toThrow()
  const anotherSession = createSimulatedSettings()
  expect((await anotherSession.load()).redcap).toEqual({ url: "" })
  expect(await anotherSession.loadCredentials()).toEqual({ redcap: false, openrouter: false })
})
