"""Recorrido sintético de texto pegado con transporte Ollama sin red."""

import asyncio
import json
import tempfile
from threading import Event
import unittest
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from pydantic import ValidationError

from src.cu04.adaptador_llm import LimitesLLM
from src.cu04.contracts import clinico, documental, preparacion
from src.cu04.contracts.integridad_clinica import ErrorCitaLiteral
from src.cu04.doc import leer_texto_pegado
from src.cu04.config import load_config
from src.cu04 import rcp
from src.cu04.web import create_app
from tests.test_cu04_ollama import HOST, OllamaDoble

FIELD = "fecha_ultimo_seguimiento_l"
QUOTE = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024"
ORIGINAL = "😀\r\n" + QUOTE + "\t  "


def respuesta_sintetica(payload, *, quote=QUOTE, location=None, subject="paciente", role="candidato",
                        runtime_outcome="stop", coverage=None, citation_id=None):
    data = json.loads(payload["messages"][1]["content"])
    ref = data["bloques"][0]["referencia"]
    proposal = {
        "variable_id": data["variable"]["id"], "desenlace_busqueda": "terminada",
        "bloques_evaluados": [ref] if coverage is None else coverage,
        "menciones": [{
            "id": "M1", "rol": role, "polaridad": "afirmada", "sujeto": subject,
            "valor": "12/05/2024", "fecha_hecho": {"expresion": "12/05/2024", "precision": "dia"},
            "evidencias": [{"referencia": {"bloque_id": ref if citation_id is None else citation_id,
                                          **(location or {})}, "fragmento": quote,
                            "aporta": ["mencion", "fecha_hecho"]}],
        }],
    }
    return {"done": True, "done_reason": runtime_outcome, "prompt_eval_count": 700, "eval_count": 220,
            "message": {"content": json.dumps(proposal)}}



class TextoWebTest(unittest.IsolatedAsyncioTestCase):
    text_limit = 8000
    motor_limit = 8000
    upload_lots = None
    collection = False
    ollama_asistida = False

    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        self.now = 100.0
        self.doble = OllamaDoble()
        self.doble.respuesta = self.responder
        self.quote = QUOTE
        self.location = {}
        self.subject = "paciente"
        self.role = "candidato"
        self.runtime_outcome = "stop"
        app = create_app(temp_root=self.root / "runs", settings_root=self.root / "prefs", clock=lambda: self.now,
                         ollama_transport=self.doble, text_limit=self.text_limit,
                         limites_ollama=LimitesLLM(max_caracteres_documento=self.motor_limit),
                         upload_lots=self.upload_lots, collection_demo=self.collection,
                         ollama_asistida=self.ollama_asistida)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url=HOST))
        self.headers = await self.session()
        config = (await self.client.get("/api/settings/preferences", headers=self.headers)).json()
        config["inference"].update(mode="local", localModel=self.doble.modelos[0])
        response = await self.client.put("/api/settings/preferences", headers=self.headers, json=config)
        self.assertEqual(response.status_code, 204)

    async def session(self):
        session = await self.client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        return {"Origin": HOST, "Authorization": "Bearer " + session.json()["token"]}

    def responder(self, payload):
        return respuesta_sintetica(payload, quote=self.quote, location=self.location, subject=self.subject,
                                   role=self.role, runtime_outcome=self.runtime_outcome)

    async def start(self, **overrides):
        return await self.client.post("/api/executions/text", headers=self.headers, json={
            "schemaVersion": "1.1", "text": ORIGINAL, "singlePatient": True, "fieldIds": [FIELD], **overrides,
        })

    async def result(self, **overrides):
        response = await self.start(**overrides)
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        for _ in range(100):
            status = (await self.client.get(url, headers=self.headers)).json()
            if status["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertIn(status["state"], ("completada", "completada_con_incidencias"), status)
        response = await self.client.get(url + "/result", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return url, response.json()


class TextoWebCases(TextoWebTest):
    async def test_cita_familiar_no_se_convierte_en_sugerencia_por_ningun_rol(self):
        self.role = "contextual"
        self.quote = "Familiar: " + QUOTE
        text = self.quote + "\n"
        url, result = await self.result(text=text)
        field, = result["fields"]
        self.assertEqual(field["suggestions"], [])
        self.assertIsNone(field["value"])
        self.assertTrue(any(issue["code"] == "evidencia_sujeto_incompatible" for issue in result["issues"]))
        review = (await self.client.get(url + "/review", headers=self.headers)).json()
        self.assertEqual(review["reviewedSet"]["assignments"], [])
        command = {"fieldId": FIELD, "expectedVersion": 0, "kind": "confirm_suggestion",
                   "suggestionOrigin": {"resultId": "C1", "mentionId": "M1"}}
        rejected = await self.client.post(url + "/review/commands", headers=self.headers, json=command)
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(rejected.json()["detail"]["code"], "invalid_review_value")
        await self.client.delete(url, headers=self.headers)

        self.role = "candidato"
        url, result = await self.result(text=text)
        self.assertEqual(result["fields"][0]["suggestions"], [])
        self.assertTrue(any(issue["code"] == "evidencia_sujeto_incompatible"
                            for issue in result["issues"]))
        await self.client.delete(url, headers=self.headers)

        self.subject = "familiar"
        url, result = await self.result(text=text)
        self.assertEqual(result["fields"][0]["suggestions"], [])
        mention = result["fields"][0]["clinicalResults"][0]["mentions"][0]
        self.assertEqual(mention["subject"], "familiar")
        self.assertEqual(mention["evidence"][0]["fragmento"], self.quote)
        self.assertFalse(any(issue["code"] == "evidencia_sujeto_incompatible"
                             for issue in result["issues"]))

    async def test_confirma_sugerencia_textual_con_intervalo_unicode_y_sin_incorporacion(self):
        text = "😀e\u0301\r\n" + QUOTE + "\t"
        self.doble.respuesta = lambda payload: respuesta_sintetica(payload, role="contextual")
        url, automatic = await self.result(text=text)
        field, = automatic["fields"]
        self.assertIsNone(field["value"])
        suggestion, = field["suggestions"]
        self.assertEqual(suggestion["displayValue"], "12/05/2024")
        self.assertEqual(suggestion["evidence"], [{
            "bloque_id": "T1", "inicio": 5, "fin": 67, "fragmento": QUOTE,
            "supports": ["mencion", "fecha_hecho"], "documentDate": None,
        }])
        original = await self.client.get(automatic["textBlocks"][0]["textUrl"], headers=self.headers)
        self.assertEqual(original.json()["text"], text)
        self.assertEqual(text[5:67], QUOTE)
        review = (await self.client.get(url + "/review", headers=self.headers)).json()
        self.assertEqual(review["reviewedSet"]["assignments"], [])
        origin = {key: suggestion[key] for key in ("resultId", "mentionId")}
        command = {"fieldId": FIELD, "expectedVersion": 0, "kind": "confirm_suggestion", "suggestionOrigin": origin}
        denied = await self.client.post(url + "/review/commands", headers=await self.session(), json=command)
        self.assertEqual(denied.status_code, 404)
        override = await self.client.post(url + "/review/commands", headers=self.headers, json={
            **command, "value": {"kind": "date_dmy", "value": "01/01/2025"},
        })
        self.assertEqual(override.status_code, 422)
        response = await self.client.post(url + "/review/commands", headers=self.headers, json=command)
        self.assertEqual(response.status_code, 200, response.text)
        review = response.json()["review"]
        self.assertEqual(review["schemaVersion"], "1.1")
        decision, = review["decisions"]
        self.assertEqual(decision["suggestionOrigins"], [origin])
        self.assertEqual(decision["value"], {"kind": "date_dmy", "value": "12/05/2024"})
        self.assertEqual((await self.client.post(url + "/review/commands", headers=self.headers,
                                                 json=command)).status_code, 409)
        self.assertEqual((await self.client.get(url + "/result", headers=self.headers)).json(), automatic)
        for suffix in ("/csv/preview", "/csv/download", "/redcap/preview",
                       "/redcap/operations/falso/confirm", "/redcap/operations/falso/reconcile"):
            blocked = await self.client.post(url + suffix, headers=self.headers)
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(blocked.json()["detail"]["code"], "text_review_only")

    async def test_cita_unicode_revision_original_autorizado_y_sin_destino(self):
        cap = (await self.client.get("/api/presentation?version=1.1", headers=self.headers)).json()
        self.assertEqual(cap["schemaVersion"], "1.1")
        self.assertEqual(cap["text"]["maxCodePoints"], 8000)
        url, result = await self.result()
        self.assertEqual(result["schemaVersion"], "1.1")
        self.assertEqual(result["modality"], "texto_pegado")
        self.assertNotIn("documents", result)
        field, = result["fields"]
        self.assertEqual((field["id"], field["value"], field["preparationState"]),
                         (FIELD, "12/05/2024", "validado"))
        evidence, = field["evidence"]
        self.assertEqual(evidence, {"bloque_id": "T1", "inicio": 3, "fin": 65, "fragmento": QUOTE})
        original = result["textBlocks"][0]["textUrl"]
        response = await self.client.get(original, headers=self.headers)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json(), {"schemaVersion": "1.1", "blockId": "T1", "order": 1, "text": ORIGINAL})
        other = await self.session()
        self.assertEqual((await self.client.get(original, headers=other)).status_code, 404)
        self.assertEqual((await self.client.get(url + "/review", headers=other)).status_code, 404)
        self.assertEqual((await self.client.get(url + "/result", headers=other)).status_code, 404)
        accepted = await self.client.post(url + "/review/commands", headers=self.headers, json={
            "fieldId": FIELD, "expectedVersion": 0, "kind": "accept",
        })
        self.assertEqual(accepted.status_code, 200, accepted.text)
        snap = accepted.json()["review"]
        self.assertEqual(snap["schemaVersion"], "1.1")
        self.assertEqual(snap["reviewedSet"]["base"]["preparationVersion"], "1.1")
        for destination in ("csv", "redcap"):
            response = await self.client.get(url + "/" + destination, headers=self.headers)
            self.assertEqual(response.json()["reason"], "text_review_only")
        self.assertEqual(list((self.root / "runs").glob("run-*")), [])
        self.assertEqual(len(self.doble.chats), 1)
        payload, = self.doble.chats
        self.assertFalse(payload["truncate"])
        self.assertEqual(payload["keep_alive"], 0)
        request = json.loads(payload["messages"][1]["content"])
        self.assertEqual(request["bloques"], [{"referencia": "1", "texto": ORIGINAL}])
        defs = payload["format"]["$defs"]
        self.assertEqual(defs["ReferenciaBloqueTexto"], {"type": "string", "enum": ["1"]})
        self.assertEqual(defs["CitaPropuestaTexto"]["properties"]["bloque_id"], defs["ReferenciaBloqueTexto"])
        await self.client.delete(url, headers=self.headers)
        self.assertEqual((await self.client.get(original, headers=self.headers)).status_code, 404)

    async def test_admision_estricta_y_diagnosticos_sin_contenido(self):
        canary = "CANARIO-015"
        for changes, code in [
            ({"text": " \t\r\n"}, "invalid_text"),
            ({"singlePatient": False}, "single_patient_required"),
            ({"fieldIds": []}, "invalid_fields"),
            ({"files": [canary]}, "invalid_text"),
            ({"text": "😀" * 8001}, "text_too_long"),
        ]:
            with self.subTest(code=code):
                response = await self.start(**changes)
                self.assertIn(response.status_code, (413, 422), response.text)
                self.assertEqual(response.json()["detail"]["code"], code)
                self.assertNotIn(canary, response.text)
        self.assertFalse(self.doble.chats)


    async def test_desambiguacion_posicional_y_atribucion(self):
        repeated = QUOTE + "\n" + QUOTE
        family = "Familiar: " + QUOTE + "\nPaciente: " + QUOTE
        for text, quote, bounds, issue in [
            (repeated, QUOTE, {}, "cita_posicion_ambigua"),
            (ORIGINAL, QUOTE, {"inicio": 2, "fin": 64}, "cita_intervalo_invalido"),
            (ORIGINAL, "Cita inexistente CANARIO-016", {}, "cita_no_literal"),
            (family, QUOTE, {"inicio": 10, "fin": 72}, "evidencia_sujeto_incompatible"),
        ]:
            with self.subTest(issue=issue):
                self.quote, self.location = quote, bounds
                with self.assertLogs("cu04.diagnosticos", level="WARNING") as logs:
                    url, result = await self.result(text=text)
                self.assertIn(issue, [item["code"] for item in result["issues"]])
                self.assertIsNone(result["fields"][0]["value"])
                self.assertFalse(result["fields"][0]["evidence"])
                self.assertNotIn(quote, "\n".join(logs.output))
                await self.client.delete(url, headers=self.headers)
        self.quote, self.location = QUOTE, {"inicio": 63, "fin": 125}
        _, result = await self.result(text=repeated)
        self.assertEqual(result["fields"][0]["evidence"][0]["inicio"], 63)
        self.assertEqual(result["fields"][0]["value"], "12/05/2024")

    async def test_referencias_compactas_no_acreditan_cobertura_y_metricas_sin_contenido(self):
        for extra, code, examined in (
            ({"coverage": ["NO_ENVIADO"], "citation_id": "1"}, "cobertura_referencia_no_enviada", 0),
            ({"coverage": [], "citation_id": "1"}, "evidencia_referencia_no_examinada", 0),
            ({"coverage": ["1"], "citation_id": "T1"}, "evidencia_referencia_no_examinada", 1),
        ):
            with self.subTest(extra=extra):
                self.doble.respuesta = lambda payload: respuesta_sintetica(payload, **extra)
                with self.assertLogs("cu04.inferencia.metricas", level="INFO") as logs:
                    url, result = await self.result()
                self.assertIn(code, [issue["code"] for issue in result["issues"]])
                field, = result["fields"]
                self.assertIsNone(field["value"])
                self.assertFalse(field["evidence"])
                self.assertFalse(field["suggestions"])
                record, = logs.records
                self.assertEqual(record.cu04["bloques_enviados"], 1)
                self.assertEqual(record.cu04["bloques_examinados"], examined)
                self.assertEqual(record.cu04["menciones_descartadas"], 1)
                self.assertEqual((record.cu04["tokens_entrada"], record.cu04["tokens_salida"]), (700, 220))
                for content in (QUOTE, "NO_ENVIADO", "T1"):
                    self.assertNotIn(content, record.getMessage())
                await self.client.delete(url, headers=self.headers)

    async def test_cuerpo_estricto_y_barreras_de_destino(self):
        for body in [
            b'{"text":"a","text":"CANARIO-017"}',
            b'{"schemaVersion":"1.1","text":"\\ud800","singlePatient":true,"fieldIds":["fecha_ultimo_seguimiento_l"]}',
        ]:
            response = await self.client.post("/api/executions/text", headers={
                **self.headers, "Content-Type": "application/json",
            }, content=body)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn("CANARIO-017", response.text)
        self.assertFalse(self.doble.chats)
        url, _ = await self.result()
        for suffix in ("/csv/preview", "/csv/download", "/redcap/preview",
                       "/redcap/operations/falso/confirm", "/redcap/operations/falso/reconcile"):
            response = await self.client.post(url + suffix, headers=self.headers)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["detail"]["code"], "text_review_only")
        # El original usa una ruta distinta de PDF.
        self.assertEqual((await self.client.get(url + "/documents/T1", headers=self.headers)).status_code, 404)

    async def test_expiracion_revoca_original_y_revision(self):
        url, result = await self.result()
        original = result["textBlocks"][0]["textUrl"]
        self.now += 1801
        for path in (url, url + "/result", original, url + "/review"):
            self.assertEqual((await self.client.get(path, headers=self.headers)).status_code, 401)

    async def test_cierre_revoca_una_respuesta_tardia_del_motor(self):
        entered = Event()
        release = Event()

        def respond_late(payload):
            entered.set()
            if not release.wait(5):
                raise AssertionError("El doble no recibió la señal de liberación")
            return self.responder(payload)

        self.doble.respuesta = respond_late
        response = await self.start()
        self.assertEqual(response.status_code, 202)
        url = response.headers["location"]
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            self.assertEqual((await self.client.delete(url, headers=self.headers)).status_code, 204)
        finally:
            release.set()
        for path in (url + "/result", url + "/text-blocks/T1", url + "/review"):
            self.assertEqual((await self.client.get(path, headers=self.headers)).status_code, 404)
        self.doble.respuesta = self.responder
        for _ in range(100):
            next_run = await self.start()
            if next_run.status_code != 409:
                break
            await asyncio.sleep(.01)
        self.assertEqual(next_run.status_code, 202)
        self.assertNotEqual(next_run.headers["location"], url)
        next_url = next_run.headers["location"]
        for _ in range(100):
            next_status = (await self.client.get(next_url, headers=self.headers)).json()["state"]
            if next_status not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertIn(next_status, ("completada", "completada_con_incidencias"))

    async def test_texto_propio_sigue_bloqueado_con_nube_activa(self):
        self.doble.estado_cloud = {"cloud": {"disabled": False}}
        response = await self.start()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "ollama_cloud_enabled")
        self.assertFalse(self.doble.chats)

    async def test_limite_exacto_y_salida_truncada_comunicada(self):
        self.runtime_outcome = "length"
        self.quote = "Cita que no existe"
        text = ORIGINAL + "😀" * (8000 - len(ORIGINAL))
        _, result = await self.result(text=text)
        received = json.loads(self.doble.chats[0]["messages"][1]["content"])
        self.assertEqual(received["bloques"][0]["texto"], text)
        self.assertFalse(self.doble.chats[0]["truncate"])
        field, = result["fields"]
        self.assertEqual(field["clinicalState"], "ambiguo_o_insuficiente")
        self.assertEqual(field["clinicalResults"][0]["coverage"]["outcome"], "truncada")


class TextoBudgetCases(TextoWebTest):
    motor_limit = 100

    async def test_el_presupuesto_del_motor_no_define_la_admision(self):
        text = "😀" * 101
        self.assertEqual(leer_texto_pegado(text, True).bloques[0].contenido, text)
        response = await self.start(text=text)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"]["code"], "text_exceeds_inference_budget")
        self.assertIn("100", response.json()["detail"]["message"])
        self.assertFalse(self.doble.chats)


class TextoContractTest(unittest.TestCase):
    def test_variantes_textuales_estrictas_y_revalidacion_de_ambas_familias(self):
        doc = leer_texto_pegado(ORIGINAL, True)
        self.assertEqual(documental.desde_json(documental.a_json(doc)), doc)
        wrong_doc = {**doc.model_dump(), "version_esquema": "9.0"}
        with self.assertRaises(ValidationError):
            documental.desde_datos(wrong_doc)
        cita = {
            "referencia": {"bloque_id": "T1", "inicio": 3, "fin": 65},
            "fragmento": QUOTE, "aporta": ["mencion", "fecha_hecho"],
        }
        cfg = json.loads((Path(__file__).parent / "fixtures" / "onco_309_342_367.json").read_text())
        lots = load_config(Path("config/lotes"), piloto=cfg)
        for configuration, expected in ((cfg, "1.1"), (lots, "2.1")):
            with self.subTest(version=expected):
                data = {
                    "esquema": "CLI-001", "version_esquema": "1.2", "modalidad": "texto_pegado",
                    "entrada_documental_id": doc.id, "resultados": [{
                        "id": "C1", "variable_id": FIELD, "definicion_ref": cfg["fields"][2]["rule_ref"],
                        "estado": "respaldado", "cobertura": {
                            "desenlace_busqueda": "terminada",
                            "bloques_evaluados": [{"bloque_id": "T1"}], "bloques_parciales": [],
                        }, "menciones": [{
                            "id": "M1", "rol": "candidato", "polaridad": "afirmada", "sujeto": "paciente",
                            "valor": "12/05/2024", "fecha_hecho": {"expresion": "12/05/2024", "precision": "dia"},
                            "evidencias": [cita],
                        }],
                    }],
                }
                salida = clinico.desde_datos(data, doc)
                self.assertEqual(clinico.desde_json(clinico.a_json(salida), doc), salida)
                ids = frozenset({FIELD})
                preparada, _ = rcp.preparar(doc, salida, configuration, field_ids=ids)
                self.assertEqual(preparada.version_esquema, expected)
                self.assertEqual(preparada.campos[0].valor_preparado, "12/05/2024")
                self.assertEqual(rcp.verificar_preparacion(preparacion.a_json(preparada), doc, salida, configuration,
                                                          field_ids=ids), preparada)
        data["resultados"][0]["menciones"][0]["evidencias"][0]["referencia"]["fin"] = 64
        with self.assertRaises(ErrorCitaLiteral):
            clinico.desde_datos(data, doc)
