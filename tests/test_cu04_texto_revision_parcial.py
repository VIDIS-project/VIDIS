"""Revisión integrada de cobertura y dependencias con una entrada textual sintética."""

import asyncio
import csv
import io
from contextlib import AsyncExitStack
import json
from pathlib import Path
import tempfile
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04.ollama import ErrorOllama
from src.cu04.web import create_app
from tests.test_cu04_ollama import HOST, OllamaDoble

ROOT = Path(__file__).resolve().parents[1]
from tests.text_review_124 import CASE, FIELDS, TEXT, respond

TREATMENT, TOTAL, SCHEME, CYCLES, START, PROGRESSION = FIELDS


class SyntheticResponderContractTest(unittest.TestCase):
    def payload(self, *, field=TOTAL, text=TEXT):
        prompt = {"variable": {"id": field}, "bloques": [{"referencia": "1", "texto": text}]}
        return {"messages": [{"role": "system", "content": "sintético"},
                              {"role": "user", "content": json.dumps(prompt)}]}

    def test_double_rechaza_texto_o_variable_fuera_del_escenario_sintetico(self):
        for payload in (self.payload(text=TEXT + " otro texto"), self.payload(field="variable_ajena")):
            with self.subTest(payload=payload):
                with self.assertRaises(ErrorOllama) as raised:
                    respond(payload)
                self.assertEqual(raised.exception.codigo, "ollama_response_invalid")


class TextoRevisionParcialTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cu04-124-text-review-")
        self.addCleanup(self.temp.cleanup)
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        root = Path(self.temp.name)
        self.ollama = OllamaDoble()
        self.ollama.respuesta = respond
        app = create_app(temp_root=root / "runs", settings_root=root / "settings",
                         ollama_transport=self.ollama, upload_lots=ROOT / "config/lotes", ollama_asistida=False)
        await self.stack.enter_async_context(app.router.lifespan_context(app))
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url=HOST,
                                  headers={"Origin": HOST})
        self.addAsyncCleanup(self.client.aclose)
        session = await self.client.post("/api/session", headers={"X-CU04-Session": "new"})
        self.assertEqual(session.status_code, 201, session.text)
        self.client.headers["Authorization"] = "Bearer " + session.json()["token"]
        preferences = (await self.client.get("/api/settings/preferences")).json()
        preferences["inference"].update(mode="local", localModel=self.ollama.modelos[0])
        self.assertEqual((await self.client.put("/api/settings/preferences", json=preferences)).status_code, 204)

    async def run_text(self):
        response = await self.client.post("/api/executions/text", json={
            "schemaVersion": "1.1", "text": TEXT, "singlePatient": True, "fieldIds": FIELDS,
        })
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        for _ in range(300):
            status = (await self.client.get(url)).json()
            if status["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertIn(status["state"], ("completada", "completada_con_incidencias"), status)
        result_response = await self.client.get(url + "/result")
        self.assertEqual(result_response.status_code, 200, result_response.text)
        return url, result_response.json()

    async def command(self, url, field, kind, version, value=None, *, status=200):
        body = {"fieldId": field, "kind": kind, "expectedVersion": version}
        if value is not None:
            body["value"] = value
        response = await self.client.post(url + "/review/commands", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def confirm_suggestion(self, url, field, version, suggestion):
        response = await self.client.post(url + "/review/commands", json={
            "fieldId": field, "kind": "confirm_suggestion", "expectedVersion": version,
            "suggestionOrigin": {"resultId": suggestion["resultId"], "mentionId": suggestion["mentionId"]},
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_csv_generico_conserva_ausencia_y_neutraliza_texto_revisado(self):
        url, _ = await self.run_text()
        await self.command(url, TREATMENT, "accept", 0)
        await self.command(url, CYCLES, "accept", 1)
        literal = '\u200b＝"fórmula,"\nsegunda línea'
        await self.command(url, SCHEME, "correct", 2, {"kind": "text", "value": literal})
        preview = await self.client.post(url + "/research-csv/preview", json={"expectedVersion": 3})
        self.assertEqual(preview.status_code, 200, preview.text)
        download = await self.client.post(url + "/research-csv/download", json={"previewId": preview.json()["previewId"]})
        self.assertEqual(download.status_code, 200, download.text)
        content = download.content.decode("utf-8")
        self.assertEqual(content, preview.json()["csv"])
        rows = list(csv.DictReader(io.StringIO(content, newline="")))
        scheme, = [row for row in rows if row["variable"] == SCHEME]
        self.assertEqual(scheme, {
            "variable": SCHEME, "valor": "'" + literal, "codigo": "", "estado_revision": "corrected",
            "estado_clinico": "respaldado", "alcance": "solo_revision",
        })
        cycles, = [row for row in rows if row["variable"] == CYCLES]
        self.assertEqual((cycles["valor"], cycles["codigo"], cycles["estado_revision"], cycles["estado_clinico"]),
                         ("", "", "empty", "ambiguo_o_insuficiente"))
        pending, = [row for row in rows if row["variable"] == TOTAL]
        self.assertEqual((pending["valor"], pending["codigo"], pending["estado_revision"]), ("", "", "pending"))
        treatment = {row["codigo"]: row["valor"] for row in rows if row["variable"] == TREATMENT}
        self.assertEqual(treatment["2"], "Sí")
        self.assertTrue(any(value == "" for value in treatment.values()))
        self.assertNotIn(CASE["mentions"][2]["quote"], content)

    async def test_resultados_textuales_mixtos_revision_integridad_y_dependencias(self):
        url, automatic = await self.run_text()
        results = {field["id"]: field for field in automatic["fields"]}

        # T03/T08: el mismo hecho familiar y del paciente conserva citas contextuales
        # separadas; el intervalo inválido se registra y no navega.
        treatment = results[TREATMENT]
        mentions = treatment["clinicalResults"][0]["mentions"]
        self.assertEqual([(m["subject"], m["evidence"][0]["fragmento"]) for m in mentions],
                         [("familiar", CASE["mentions"][0]["quote"]), ("paciente", CASE["mentions"][1]["quote"])])
        for item, mention in zip(CASE["mentions"][:2], mentions, strict=True):
            start = TEXT.index(item["quote"])
            evidence, = mention["evidence"]
            self.assertEqual((evidence["inicio"], evidence["fin"], evidence["fragmento"]),
                             (start, start + len(item["quote"]), item["quote"]))
        self.assertTrue(treatment["value"])
        bad = results[PROGRESSION]
        self.assertIsNone(bad["value"])
        self.assertFalse(bad["evidence"])
        self.assertTrue(any(issue["code"] == "cita_intervalo_invalido" for issue in automatic["issues"]))
        original_url = automatic["textBlocks"][0]["textUrl"]
        original = (await self.client.get(original_url)).json()["text"]
        self.assertEqual(original, TEXT)
        foreign = await self.client.post("/api/session", headers={"X-CU04-Session": "new"})
        foreign_headers = {"Origin": HOST, "Authorization": "Bearer " + foreign.json()["token"]}
        self.assertEqual((await self.client.get(original_url, headers=foreign_headers)).status_code, 404)

        # T04/T09: agotamiento de una variable no convierte el resto de la
        # ejecución en no_encontrado ni prepara un valor sin cobertura.
        self.assertEqual(results[CYCLES]["clinicalResults"][0]["coverage"]["outcome"], "interrumpida")
        self.assertEqual(results[CYCLES]["clinicalState"], "ambiguo_o_insuficiente")
        self.assertIsNone(results[CYCLES]["value"])
        self.assertNotEqual(results[CYCLES]["clinicalState"], "no_encontrado")
        self.assertIsNone(results[TOTAL]["value"])
        suggestion, = results[TOTAL]["suggestions"]
        self.assertEqual(suggestion["displayValue"], "1")
        self.assertEqual(suggestion["evidence"][0]["fragmento"], CASE["mentions"][2]["quote"])
        self.assertEqual(results[SCHEME]["value"], "esquema Alfa")

        review = (await self.client.get(url + "/review")).json()
        self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], "2.1")
        review_fields = {field["fieldId"]: field for field in review["fields"]}
        self.assertEqual(review_fields[SCHEME]["visibility"]["condition"]["ruleRef"], "R4")

        # T05: decisiones humanas conservan la evidencia automática; luego una
        # corrección de la dependencia debe invalidar efectivamente los valores.
        await self.command(url, TREATMENT, "accept", 0)
        confirmed = await self.confirm_suggestion(url, TOTAL, 1, suggestion)
        total_decision = next(item for item in confirmed["review"]["decisions"] if item["fieldId"] == TOTAL)
        self.assertEqual(total_decision["kind"], "confirm_suggestion")
        self.assertEqual(total_decision["source"], "humana")
        self.assertEqual(total_decision["suggestionOrigins"], [{
            "resultId": suggestion["resultId"], "mentionId": suggestion["mentionId"],
        }])
        await self.command(url, SCHEME, "accept", 2)
        await self.command(url, START, "accept", 3)
        rejected = await self.command(url, PROGRESSION, "reject", 4)
        progression_decision = next(item for item in rejected["review"]["decisions"]
                                    if item["fieldId"] == PROGRESSION)
        self.assertEqual((progression_decision["kind"], progression_decision["source"]), ("reject", "humana"))
        empty = await self.command(url, CYCLES, "leave_empty", 5)
        self.assertEqual(empty["review"]["fields"][[f["fieldId"] for f in empty["review"]["fields"]].index(CYCLES)]["state"], "empty")
        await self.command(url, CYCLES, "undo", 6)
        stale = await self.command(url, TOTAL, "correct", 6,
                                   {"kind": "number", "value": "0"}, status=409)
        self.assertEqual(stale["detail"]["code"], "review_version_conflict")
        changed = await self.command(url, TOTAL, "correct", 7, {"kind": "number", "value": "0"})
        self.assertEqual(set(changed["invalidatedFieldIds"]), {SCHEME, START})
        snapshot = {field["fieldId"]: field for field in changed["review"]["fields"]}
        self.assertEqual(snapshot[SCHEME]["state"], "pending")
        self.assertEqual(snapshot[START]["state"], "pending")
        self.assertEqual(snapshot[SCHEME]["invalidation"]["causedByFieldId"], TOTAL)
        self.assertEqual(snapshot[START]["invalidation"]["causedByFieldId"], TOTAL)

        # La revisión no reescribe resultados ni literales citados.
        self.assertEqual((await self.client.get(url + "/result")).json(), automatic)
        self.assertEqual((await self.client.get(original_url)).json()["text"], TEXT)
        for dest in ("csv", "redcap"):
            self.assertEqual((await self.client.get(url + "/" + dest)).json()["available"], False)
            blocked = await self.client.post(url + f"/{dest}/preview", headers=self.client.headers)
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(blocked.json()["detail"]["code"], "text_review_only")


if __name__ == "__main__":
    unittest.main()
