"""REV-001-CA16–17. Ajustes por HTTP con datos y credenciales sintéticos."""

import asyncio
import io
import json
import logging
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from src.cu04.web import create_app

ORIGIN = "http://127.0.0.1:8000"
PREFERENCES = "/api/settings/preferences"
CREDENTIALS = "/api/settings/credentials"
REDCAP = CREDENTIALS + "/redcap"
OPENROUTER = CREDENTIALS + "/openrouter"
VALUES = {
    "inference": {"mode": "rules", "runtime": "ollama", "localModel": "",
                  "provider": "openrouter", "apiModel": "api-general"},
    "redcap": {"url": "https://redcap-pruebas.invalid/api/"},
}
FIRST = "synthetic-token-first"
SECOND = "synthetic-token-second"
KEY = "synthetic-openrouter-key"


class FakeVault:
    def __init__(self):
        self.items = {}
        self.available = True
        self.fail_write = False

    def get(self, target):
        if not self.available:
            raise RuntimeError(f"Sensitive vault diagnostic {FIRST}")
        return self.items.get(target)

    def put(self, target, secret):
        if not self.available or self.fail_write:
            raise RuntimeError(f"Sensitive vault diagnostic {secret}")
        self.items[target] = secret

    def delete(self, target):
        if not self.available:
            raise RuntimeError(f"Sensitive vault diagnostic {FIRST}")
        del self.items[target]


class SettingsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.vault = FakeVault()

    @asynccontextmanager
    async def client(self, **config):
        app = create_app(temp_root=self.root / "temp", **config)
        async with (app.router.lifespan_context(app),
                    AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN) as client):
            yield client

    def config(self):
        return {"settings_root": self.root / "settings", "credential_store": self.vault}

    async def session(self, client):
        response = await client.post("/api/session", headers={"Origin": ORIGIN, "X-CU04-Session": "new"})
        return {"Origin": ORIGIN, "Authorization": f"Bearer {response.json()['token']}"}

    async def test_settings_endpoints_require_session_and_mutations_validate_origin(self):
        async with self.client() as client:
            for method, url, kwargs in (
                ("GET", PREFERENCES, {}), ("GET", CREDENTIALS, {}),
                ("PUT", PREFERENCES, {"json": VALUES}),
                ("PUT", REDCAP, {"json": {"action": "configure", "secret": FIRST}}),
                ("DELETE", REDCAP, {}),
            ):
                with self.subTest(method=method, url=url):
                    result = await client.request(method, url, headers={"Origin": ORIGIN}, **kwargs)
                    self.assertEqual(result.status_code, 401)
            headers = await self.session(client)
            for origin in (None, "http://evil.invalid", "http://127.0.0.1:5173"):
                access = {key: value for key, value in headers.items() if key != "Origin"}
                if origin:
                    access["Origin"] = origin
                result = await client.put(REDCAP, headers=access, json={"action": "configure", "secret": FIRST})
                self.assertEqual(result.status_code, 403)

    async def test_preferences_and_credential_status_survive_close_and_restart(self):
        async with self.client(**self.config()) as client:
            headers = await self.session(client)
            self.assertEqual((await client.put(PREFERENCES, headers=headers, json=VALUES)).status_code, 204)
            result = await client.put(REDCAP, headers=headers, json={"action": "configure", "secret": FIRST})
            self.assertEqual(result.json(), {"configured": True})
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(self.vault.items, {"redcap": FIRST})
            started = await client.post("/api/executions", headers=headers, json={
                "exampleId": "consulta", "singlePatient": True, "fieldIds": ["tipo_tumor1"],
            })
            run_url = started.headers["location"]
            self.assertEqual((await client.delete(run_url, headers=headers)).status_code, 204)

        async with self.client(**self.config()) as client:
            self.assertEqual((await client.get(PREFERENCES, headers=headers)).status_code, 401)
            headers = await self.session(client)
            self.assertEqual((await client.get(run_url, headers=headers)).status_code, 404)
            self.assertEqual((await client.get(PREFERENCES, headers=headers)).json(), VALUES)
            self.assertEqual((await client.get(CREDENTIALS, headers=headers)).json(), {
                "redcap": True, "openrouter": False,
            })

        preferences = self.root / "settings" / "preferences.json"
        self.assertNotIn(FIRST, preferences.read_text(encoding="utf-8"))
        self.assertFalse(list((self.root / "temp").glob("run-*")))
        if os.name != "nt":
            self.assertEqual(preferences.stat().st_mode & 0o777, 0o600)
            self.assertEqual(preferences.parent.stat().st_mode & 0o777, 0o700)

    async def test_legacy_fictitious_preferences_survive_loading_without_choosing_rules(self):
        async with self.client(**self.config()) as client:
            headers = await self.session(client)
            self.assertEqual((await client.put(PREFERENCES, headers=headers, json=VALUES)).status_code, 204)
            fichero = self.root / "settings" / "preferences.json"
            anterior = {**VALUES, "inference": {**VALUES["inference"], "mode": "local", "localModel": "ollama-light"}}
            fichero.write_text(json.dumps(anterior), encoding="utf-8")
            respuesta = await client.get(PREFERENCES, headers=headers)
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.json()["inference"]["mode"], "local")
            self.assertEqual(respuesta.json()["inference"]["localModel"], "")
            inicio = await client.post("/api/executions", headers=headers, json={
                "exampleId": "consulta", "singlePatient": True, "fieldIds": ["tipo_tumor1"],
            })
            self.assertEqual(inicio.json()["detail"]["code"], "ollama_model_missing")

    async def test_credential_actions_and_failures_never_reflect_or_log_secrets(self):
        captured = io.StringIO()
        handler = logging.StreamHandler(captured)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        secrets = (FIRST, SECOND, KEY)
        async with self.client(**self.config()) as client:
            headers = await self.session(client)
            for url, action, secret, expected in (
                (REDCAP, "replace", FIRST, 409),
                (REDCAP, "configure", FIRST, 200),
                (REDCAP, "configure", SECOND, 409),
                (REDCAP, "replace", SECOND, 200),
                (OPENROUTER, "configure", KEY, 200),
                (OPENROUTER, "no-such-action", KEY, 422),
            ):
                result = await client.put(url, headers=headers, json={"action": action, "secret": secret})
                self.assertEqual(result.status_code, expected, result.text)
                self.assertNotIn(secret, result.text)
            self.assertEqual(self.vault.items, {"redcap": SECOND, "openrouter": KEY})
            self.assertEqual((await client.delete(REDCAP, headers=headers)).json(), {"configured": False})
            self.assertEqual((await client.delete(REDCAP, headers=headers)).json(), {"configured": False})
            self.assertEqual(self.vault.items, {"openrouter": KEY})

            self.vault.fail_write = True
            response = await client.put(OPENROUTER, headers=headers, json={"action": "replace", "secret": FIRST})
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(FIRST, response.text)
            self.assertEqual(self.vault.items, {"openrouter": KEY})
            self.vault.available = False
            for method, path, body in (("GET", CREDENTIALS, None), ("DELETE", OPENROUTER, None),
                                       ("PUT", REDCAP, {"action": "configure", "secret": FIRST})):
                response = await client.request(method, path, headers=headers, json=body)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"]["code"], "credential_store_unavailable")
                self.assertTrue(all(secret not in response.text for secret in secrets))
            self.assertEqual((await client.put(PREFERENCES, headers=headers, json=VALUES)).status_code, 204)
            self.assertEqual(self.vault.items, {"openrouter": KEY})
        self.assertTrue(all(secret not in captured.getvalue() for secret in secrets))
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertTrue(all(secret.encode() not in path.read_bytes() for secret in secrets))

    async def test_preferences_reject_unlisted_destinations_and_secret_fields(self):
        async with self.client(**self.config()) as client:
            headers = await self.session(client)
            for url in (
                "http://redcap-pruebas.invalid/api", "https://another.invalid/api",
                f"https://redcap-pruebas.invalid/api/?token={FIRST}",
                f"https://{FIRST}@redcap-pruebas.invalid/api/",
                f"https://redcap-pruebas.invalid/api/#{FIRST}",
                "https://redcap-pruebas.invalid:8443/api",
                "https://redcap-pruebas.invalid.evil.invalid/api",
            ):
                response = await client.put(PREFERENCES, headers=headers, json={**VALUES, "redcap": {"url": url}})
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(FIRST, response.text)
            invalid = await client.put(PREFERENCES, headers=headers, json={**VALUES, "token": FIRST})
            self.assertEqual(invalid.status_code, 422)
            self.assertNotIn(FIRST, invalid.text)
            self.assertEqual((await client.get(PREFERENCES, headers=headers)).json()["redcap"], {"url": ""})

    async def test_openapi_declares_secret_only_on_input_and_queries_are_rejected(self):
        async with self.client(**self.config()) as client:
            schema = (await client.get("/api/openapi.json")).json()["components"]["schemas"]
            self.assertTrue(schema["CredentialUpdate"]["properties"]["secret"]["writeOnly"])
            self.assertEqual(set(schema["CredentialStatus"]["properties"]), {"configured"})
            self.assertEqual(set(schema["CredentialStatuses"]["properties"]), {"redcap", "openrouter"})
            headers = await self.session(client)
            result = await client.put(REDCAP, headers=headers, params={"secret": FIRST},
                                      json={"action": "configure", "secret": FIRST})
            self.assertEqual(result.status_code, 422)
            self.assertNotIn(FIRST, result.text)
            self.assertEqual(self.vault.items, {})

    async def test_preference_write_failure_preserves_previous_file(self):
        async with self.client(**self.config()) as client:
            headers = await self.session(client)
            self.assertEqual((await client.put(PREFERENCES, headers=headers, json=VALUES)).status_code, 204)
            with patch.object(Path, "replace", side_effect=OSError(FIRST)):
                result = await client.put(PREFERENCES, headers=headers, json={**VALUES, "redcap": {"url": ""}})
            self.assertEqual(result.status_code, 503)
            self.assertNotIn(FIRST, result.text)
            self.assertEqual((await client.get(PREFERENCES, headers=headers)).json(), VALUES)
            self.assertFalse(list((self.root / "settings").glob("preferences-*")))

    async def test_simultaneous_configurations_do_not_override_each_other(self):
        async with self.client(**self.config()) as client:
            headers = await self.session(client)
            responses = await asyncio.gather(*[
                client.put(REDCAP, headers=headers, json={"action": "configure", "secret": secret})
                for secret in (FIRST, SECOND)
            ])
            self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
            accepted_secret = FIRST if responses[0].status_code == 200 else SECOND
            self.assertEqual(self.vault.items["redcap"], accepted_secret)
