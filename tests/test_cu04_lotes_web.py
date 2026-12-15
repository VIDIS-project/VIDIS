import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from tests.lotes_synthetic_server import TRATAMIENTOS, app_ensayo, muestra_pdf, redcap, respuesta_muestra, visibilidad_pdf
from tests.test_cu04_ollama import HOST, OllamaDoble


class LotesWebTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.ollama = OllamaDoble()
        self.ollama.respuesta = respuesta_muestra
        self.redcap = redcap.RedcapTransport()
        app = app_ensayo(Path(root.name), self.ollama, self.redcap)
        session = app.router.lifespan_context(app)
        await session.__aenter__()
        self.addAsyncCleanup(session.__aexit__, None, None, None)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url=HOST)
        self.addAsyncCleanup(self.client.aclose)
        response = await self.client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        self.client.headers.update({"Origin": HOST, "Authorization": "Bearer " + response.json()["token"]})

    async def ejecutar(self, fields, pdf=None):
        response = await self.client.post(
            "/api/executions/uploads",
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": fields})},
            files={"files": ("muestra.pdf", muestra_pdf() if pdf is None else pdf, "application/pdf")},
        )
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        for _ in range(300):
            estado = (await self.client.get(url)).json()
            if estado["state"] not in ("en_curso", "recibida"):
                return url, estado
            await asyncio.sleep(.01)
        self.fail("La ejecución sintética no terminó")

    async def test_recorrido_tipado_y_bloqueo_tras_correcciones(self):
        presentation = (await self.client.get("/api/presentation")).json()
        originales = ["tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"]
        campos_muestra = ["codigo", "cantidad", "fecha", "tipo"]
        self.assertEqual(presentation["fieldIds"], originales)
        self.assertEqual(presentation["uploadFieldIds"], originales + campos_muestra + ["lineas_ensayo", "inicio_ensayo"])
        url, estado = await self.ejecutar(campos_muestra)
        self.assertEqual(estado["state"], "completada", estado)
        resultado = (await self.client.get(url + "/result")).json()
        self.assertEqual([(field["id"], field["value"]) for field in resultado["fields"]],
                         [("codigo", "A-007"), ("cantidad", 3), ("fecha", "12/05/2024"), ("tipo", 11)])
        self.assertEqual([field["evidence"][0]["pagina"] for field in resultado["fields"]], [1] * 4)
        self.assertEqual((await self.client.get(url + "/documents/D1")).status_code, 200)
        for version, (field, kind, value) in enumerate((
            ("codigo", "text", "A-008"), ("cantidad", "number", "4"),
            ("fecha", "date_dmy", "13/05/2024"), ("tipo", "code", "22"),
        )):
            response = await self.client.post(url + "/review/commands", json={
                "expectedVersion": version, "fieldId": field, "kind": "correct",
                "value": {"kind": kind, "value": value},
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["review"]["reviewedSet"]["assignments"], [])
        snapshot = (await self.client.get(url + "/review")).json()
        self.assertEqual(len(snapshot["decisions"]), 4)
        self.assertEqual(snapshot["fields"][-1]["visibility"]["condition"]["state"], "cumplida")
        for route in ("redcap", "csv"):
            for operation in ("alta", "actualizacion"):
                response = await self.client.post(url + f"/{route}/preview", json={
                    "expectedVersion": 4, "operation": operation, "context": {"record": "SYN-001"},
                    "identityConfirmed": True,
                })
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["detail"]["code"],
                                 "csv_experimental" if route == "csv" else "redcap_incompatible_review")
        download = await self.client.post(url + "/csv/download", json={"previewId": "A" * 32})
        self.assertEqual(download.json()["detail"]["code"], "csv_experimental")
        self.assertFalse(self.redcap.writes or self.redcap.creations or self.redcap.read_count)

    async def test_seleccion_parcial(self):
        url, estado = await self.ejecutar(["tipo"])
        self.assertEqual(estado["state"], "completada", estado)
        self.assertEqual(len(self.ollama.chats), 1)
        resultado = (await self.client.get(url + "/result")).json()
        self.assertEqual([field["id"] for field in resultado["fields"]], ["tipo"])
        revision = (await self.client.get(url + "/review")).json()
        self.assertEqual(revision["fields"][0]["visibility"]["condition"]["state"], "no_evaluable")
        self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_propuesta_invalida_se_aisla_en_lote_configurable(self):
        def inventar(payload):
            response = respuesta_muestra(payload)
            content = json.loads(response["message"]["content"])
            if content["variable_id"] == "clin_fecha":
                content["menciones"][0]["evidencias"][0]["fragmento"] = "Una cita que no está en la muestra"
            response["message"]["content"] = json.dumps(content)
            return response

        self.ollama.respuesta = inventar
        with self.assertLogs("cu04.diagnosticos", level="WARNING") as logs:
            url, estado = await self.ejecutar(["tipo", "fecha", "codigo"])
        self.assertEqual(estado["state"], "completada_con_incidencias", estado)
        solicitudes = [json.loads(chat["messages"][1]["content"])["variable"] for chat in self.ollama.chats]
        self.assertEqual([v["id"] for v in solicitudes], ["clin_codigo", "clin_fecha", "clin_tipo"])
        self.assertTrue(all(v["criterios"]["clinical_scope"].startswith("Recuperar ") for v in solicitudes))
        resultado = (await self.client.get(url + "/result")).json()
        self.assertEqual([(f["id"], f["value"], f["preparationState"]) for f in resultado["fields"]], [
            ("codigo", "A-007", "validado"), ("fecha", None, "pendiente"), ("tipo", 11, "validado"),
        ])
        self.assertEqual(resultado["fields"][1]["clinicalState"], "ambiguo_o_insuficiente")
        self.assertEqual(resultado["fields"][1]["evidence"], [])
        issue, = resultado["issues"]
        self.assertEqual((issue["code"], issue["stage"], issue["variableOrdinal"]), ("cita_no_literal", "clinica", 2))
        self.assertEqual(logs.records[0].cu04["ejecucion"], issue["diagnosticId"])
        self.assertNotIn("Una cita que no está en la muestra", str((resultado, logs.output)))
        revision = (await self.client.get(url + "/review")).json()
        self.assertEqual([(f["fieldId"], f["validation"]) for f in revision["fields"]], [
            ("codigo", "validado"), ("fecha", "sin_valor"), ("tipo", "validado"),
        ])
        self.assertEqual(revision["reviewedSet"]["assignments"], [])
        self.assertFalse(self.redcap.writes or self.redcap.creations or self.redcap.read_count)

    async def test_alternativas_y_ausencia_con_cobertura(self):
        from tests.test_cu04_upload import pdf_sintetico

        def proponer(payload):
            response = respuesta_muestra(payload)
            content = json.loads(response["message"]["content"])
            if content["variable_id"] == "clin_codigo":
                primera, = content["menciones"]
                datos = json.loads(payload["messages"][1]["content"])
                bloque = next(b for b in datos["bloques"] if "Código de muestra: A-008" in b["texto"])
                segunda = {**primera, "id": "M2", "valor": "A-008", "evidencias": [
                    {**primera["evidencias"][0], "fragmento": "Código de muestra: A-008",
                     "referencia": bloque["referencia"]},
                ]}
                content["menciones"].append(segunda)
                content["relaciones"] = [{"primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion"}]
                response["message"]["content"] = json.dumps(content)
            return response

        self.ollama.respuesta = proponer
        pdf = pdf_sintetico("Código de muestra: A-007\nCódigo de muestra: A-008")
        url, estado = await self.ejecutar(["codigo", "fecha"], pdf)
        self.assertEqual(estado["state"], "completada_con_incidencias", estado)
        codigo, fecha = (await self.client.get(url + "/result")).json()["fields"]
        self.assertEqual(codigo["clinicalState"], "contradictorio")
        self.assertEqual(len(codigo["clinicalResults"][0]["mentions"]), 2)
        self.assertIsNone(codigo["value"])
        self.assertEqual(fecha["clinicalState"], "no_encontrado")
        self.assertIsNone(fecha["value"])

    async def test_piloto_y_lote_comparten_la_casilla_quimioterapia(self):
        tratamiento = "tipo_de_tratamiento1"
        for (cita, _, _), esperado in zip(TRATAMIENTOS, ("cumplida", "incumplida", "no_evaluable"), strict=True):
            with self.subTest(estado=esperado):
                url, estado = await self.ejecutar([tratamiento, "lineas_ensayo", "inicio_ensayo"], visibilidad_pdf(cita))
                self.assertIn(estado["state"], ("completada", "completada_con_incidencias"))
                revision = (await self.client.get(url + "/review")).json()
                self.assertEqual(revision["reviewedSet"]["base"]["preparationVersion"], "2.0")
                self.assertEqual([field["visibility"]["condition"]["state"] for field in revision["fields"][1:]],
                                 [esperado, esperado])
                self.assertEqual(revision["reviewedSet"]["assignments"], [])
                self.assertEqual((await self.client.delete(url)).status_code, 204)
