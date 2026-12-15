"""Matriz T10 de compatibilidad de contratos, huellas históricas y versiones HTTP."""

import asyncio
import hashlib
import json
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from experiments.formato_intermedio_poc import modelo_pydantic as poc_documental
from experiments.formato_intermedio_poc.cli_rcp import modelo_pydantic as poc_clinico
from experiments.formato_intermedio_poc.salida_rcp import modelo as poc_preparacion
from src.cu04 import rcp
from src.cu04.cli import extraer
from src.cu04.config import load_config
from src.cu04.contracts import clinico, documental, preparacion
from src.cu04.contracts.integridad_documental import ErrorIntegridad
from src.cu04.doc import leer_pdf_digital, leer_texto_pegado
from src.cu04.web import create_app
from tests.coleccion_sintetica import DATE, FIELD, FILENAME, NOTE, pdf_fixture, responder as responder_coleccion
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_rcp import campo, ejecutar as ejecutar_rcp, mencion, resultado as resultado_rcp
from tests.test_cu04_texto import ORIGINAL, QUOTE, respuesta_sintetica

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
PILOT_CONFIG = FIXTURES / "onco_309_342_367.json"
LOTS_DIR = ROOT / "config" / "lotes"

# Huellas SHA-256 de referencia en origin/main@2238769 con IDs documentales fijos.
HISTORICAL_PDF_DIGESTS = {
    "onco_digital_seguimiento.pdf": {
        "doc": ("9ddd648a5a1b996dbb545682f612c9aaafccdd6c63b7e3a8ad6a899dfdec0cda", 731),
        "cli": ("f208e9889b8b099e95471ce11baf4ae5d8604198e798b1ddd9a3b5995c36ba62", 2197),
        "rcp1": ("f20e0b66c1316a09146707bc078582ea43bd9d5c690abda149f52258e95886c9", 3743),
    },
    "onco_digital_consulta.pdf": {
        "doc": ("50fcfe19a8a8e83f3d17dd614d3119eee66d5328e21e3794fd9c4731576826e8", 694),
        "cli": ("44253a792a6e8ce1f1776585a60723d3af203b46e12145d83738c3dc84b40ad8", 2171),
        "rcp1": ("23627746071f33077217c181a7858ce7cc536f84ea385c0812898c3e64f18468", 3709),
    },
}


class CompatibilidadContratosT10Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pilot = load_config(PILOT_CONFIG)
        cls.lots = load_config(LOTS_DIR, piloto=cls.pilot)

    def test_huellas_y_bytes_historicos_pdf_con_lectores_poc(self):
        for filename, expected in HISTORICAL_PDF_DIGESTS.items():
            with self.subTest(fixture=filename):
                doc = leer_pdf_digital(FIXTURES / filename, single_patient=True).model_copy(
                    update={"id": f"doc-{filename}"}
                )
                cli = extraer(doc, self.pilot)
                rcp1, _ = rcp.preparar(doc, cli, self.pilot)

                doc_json = documental.a_json(doc)
                cli_json = clinico.a_json(cli)
                rcp_json = preparacion.a_json(rcp1)

                for key, payload in (("doc", doc_json), ("cli", cli_json), ("rcp1", rcp_json)):
                    raw = payload.encode("utf-8")
                    self.assertEqual((hashlib.sha256(raw).hexdigest(), len(raw)), expected[key], key)

                # Sin marcadores de modalidad ni versión en la familia histórica PDF.
                doc_dict = json.loads(doc_json)
                cli_dict = json.loads(cli_json)
                rcp_dict = json.loads(rcp_json)
                self.assertNotIn("modalidad", doc_dict)
                self.assertNotIn("version_esquema", doc_dict)
                self.assertNotIn("modalidad", cli_dict)
                self.assertNotIn("version_esquema", cli_dict)
                self.assertEqual(rcp_dict["version_esquema"], "1")

                # Lectura exacta mediante las rutas históricas de la PoC.
                poc_doc = poc_documental.desde_json(doc_json)
                poc_cli = poc_clinico.desde_json(cli_json, poc_doc)
                poc_rcp = poc_preparacion.desde_json(rcp_json, poc_cli)
                self.assertEqual(poc_doc, doc)
                self.assertEqual(poc_cli, cli)
                self.assertEqual(poc_rcp, rcp1)
                self.assertEqual(documental.a_json(poc_doc).encode("utf-8"), doc_json.encode("utf-8"))
                self.assertEqual(clinico.a_json(poc_cli).encode("utf-8"), cli_json.encode("utf-8"))
                self.assertEqual(preparacion.a_json(poc_rcp).encode("utf-8"), rcp_json.encode("utf-8"))

    def test_traza_historica_rcp_2_0_conserva_disyuncion_no_evaluable(self):
        salida = ejecutar_rcp(
            [campo("base", "number"), campo("fecha", "date_dmy")],
            resultado_rcp("base", mencion(1)),
            resultado_rcp("fecha", mencion("29/02/2000")),
        )
        datos = salida.model_dump(mode="json")
        datos["campos"][1]["dependencias"] = [{
            "tipo": "visibilidad",
            "regla_ref": "sintetico/disyuncion-historica",
            "expresion": "[base] = '1' or [base] = '2'",
            "estado": "no_evaluable",
            "motivo": "Expresión fuera de la gramática 2.0",
            "valores_usados": {
                "error": "La expresión contiene una condición o sintaxis no soportada",
                "expresion": None,
            },
            "aplicabilidad": "pendiente_de_determinar",
        }]
        raw = json.dumps(datos)
        leida = poc_preparacion.deserializar_json(raw, salida.clinica)
        self.assertEqual(leida.version_esquema, "2.0")
        self.assertEqual(leida.campos[1].dependencias[0].estado, "no_evaluable")
        self.assertEqual(preparacion.deserializar_json(preparacion.a_json(leida), salida.clinica), leida)

    def test_matriz_versiones_texto_estricto_asistido_y_coleccion_y_rechazos(self):
        doc_texto = leer_texto_pegado(ORIGINAL, True).model_copy(update={"id": "doc-texto-t10"})
        self.assertEqual((doc_texto.esquema, doc_texto.version_esquema, doc_texto.modalidad),
                         ("DOC-001", "1.1", "texto_pegado"))

        # Texto estricto: DOC 1.1 -> CLI 1.2 -> RCP 1.1 / 2.1
        cli_estricto = clinico.desde_datos({
            "esquema": "CLI-001", "version_esquema": "1.2", "modalidad": "texto_pegado",
            "entrada_documental_id": doc_texto.id, "resultados": [{
                "id": "C1", "variable_id": FIELD, "definicion_ref": self.pilot["fields"][2]["rule_ref"],
                "estado": "respaldado",
                "cobertura": {
                    "desenlace_busqueda": "terminada",
                    "bloques_evaluados": [{"bloque_id": "T1"}],
                    "bloques_parciales": [],
                },
                "menciones": [{
                    "id": "M1", "rol": "candidato", "polaridad": "afirmada", "sujeto": "paciente",
                    "valor": "12/05/2024", "fecha_hecho": {"expresion": "12/05/2024", "precision": "dia"},
                    "evidencias": [{
                        "referencia": {"bloque_id": "T1", "inicio": 3, "fin": 65},
                        "fragmento": QUOTE, "aporta": ["mencion", "fecha_hecho"],
                    }],
                }],
            }],
        }, doc_texto)
        selected = frozenset({FIELD})
        for config, expected_version in ((self.pilot, "1.1"), (self.lots, "2.1")):
            prep, _ = rcp.preparar(doc_texto, cli_estricto, config, field_ids=selected)
            self.assertEqual(prep.version_esquema, expected_version)
            self.assertEqual(rcp.verificar_preparacion(preparacion.a_json(prep), doc_texto, cli_estricto,
                                                       config, field_ids=selected), prep)
            for wrong in ("1", "2.0", "1.2", "2.2", "1.3", "2.3"):
                with self.assertRaises(ValidationError):
                    preparacion.deserializar_datos({**prep.model_dump(mode="json"), "version_esquema": wrong}, cli_estricto)

        # Texto asistido con pistas: DOC 1.1 -> CLI 1.4 -> RCP 1.3 / 2.3
        cli_asistido = clinico.desde_datos({
            "esquema": "CLI-001", "version_esquema": "1.4", "modalidad": "texto_pegado",
            "entrada_documental_id": doc_texto.id, "resultados": [{
                "id": "C1", "variable_id": FIELD, "definicion_ref": self.pilot["fields"][2]["rule_ref"],
                "estado": "ambiguo_o_insuficiente", "motivo": "Cobertura no acreditada",
                "cobertura": {
                    "desenlace_busqueda": "interrumpida",
                    "bloques_evaluados": [], "bloques_parciales": [],
                },
                "pistas_revision": [{
                    "id": "M1", "valor": DATE, "polaridad": "indeterminada", "sujeto": "no_determinado",
                    "bloques": [{"bloque_id": "T1"}],
                }],
            }],
        }, doc_texto)
        for config, expected_version in ((self.pilot, "1.3"), (self.lots, "2.3")):
            prep, _ = rcp.preparar(doc_texto, cli_asistido, config, field_ids=selected)
            self.assertEqual(prep.version_esquema, expected_version)
            self.assertEqual(rcp.verificar_preparacion(preparacion.a_json(prep), doc_texto, cli_asistido,
                                                       config, field_ids=selected), prep)
            for wrong in ("1", "2.0", "1.1", "2.1", "1.2", "2.2"):
                with self.assertRaises(ValidationError):
                    preparacion.deserializar_datos({**prep.model_dump(mode="json"), "version_esquema": wrong}, cli_asistido)

        # Colección: DOC 1.2 -> CLI 1.3 -> RCP 1.2 / 2.2
        doc_col = documental.desde_datos({
            "esquema": "DOC-001", "version_esquema": "1.2", "modalidad": "coleccion",
            "id": "doc-col-t10", "estado_global": "procesado_sin_incidencias_detectadas",
            "fuentes": [
                {"tipo": "texto", "orden": 1, "bloque": {"id": "T1", "orden": 1, "contenido": NOTE}},
                {"tipo": "texto", "orden": 2, "bloque": {"id": "T2", "orden": 2, "contenido": NOTE}},
            ],
            "incidencias": [],
        })
        cli_col = clinico.desde_datos({
            "esquema": "CLI-001", "version_esquema": "1.3", "modalidad": "coleccion",
            "entrada_documental_id": doc_col.id, "resultados": [{
                "id": "C1", "variable_id": FIELD, "definicion_ref": self.pilot["fields"][2]["rule_ref"],
                "estado": "ambiguo_o_insuficiente", "motivo": "Cobertura no acreditada",
                "cobertura": {"bloques_enviados": [{"tipo": "texto", "referencia": {"bloque_id": "T1"}}]},
                "pistas_revision": [{
                    "id": "M1", "valor": DATE, "polaridad": "indeterminada", "sujeto": "no_determinado",
                    "bloques": [{"tipo": "texto", "referencia": {"bloque_id": "T1"}}],
                }],
            }],
        }, doc_col)
        for config, expected_version in ((self.pilot, "1.2"), (self.lots, "2.2")):
            prep, _ = rcp.preparar(doc_col, cli_col, config, field_ids=selected)
            self.assertEqual(prep.version_esquema, expected_version)
            self.assertEqual(rcp.verificar_preparacion(preparacion.a_json(prep), doc_col, cli_col,
                                                       config, field_ids=selected), prep)
            for wrong in ("1", "2.0", "1.1", "2.1", "1.3", "2.3"):
                with self.assertRaises(ValidationError):
                    preparacion.deserializar_datos({**prep.model_dump(mode="json"), "version_esquema": wrong}, cli_col)

        # Rechazo de cruces entre entregas DOC y CLI de distinta modalidad/versión y propiedades desconocidas.
        with self.assertRaises((ValidationError, ErrorIntegridad)):
            clinico.desde_datos({**cli_col.model_dump(mode="json"), "entrada_documental_id": doc_texto.id}, doc_texto)
        with self.assertRaises((ValidationError, ErrorIntegridad)):
            clinico.desde_datos({**cli_estricto.model_dump(mode="json"), "entrada_documental_id": doc_col.id}, doc_col)
        with self.assertRaises((ValidationError, ErrorIntegridad)):
            clinico.desde_datos({**cli_asistido.model_dump(mode="json"), "entrada_documental_id": doc_col.id}, doc_col)
        with self.assertRaises(ValidationError):
            documental.desde_datos({**doc_texto.model_dump(mode="json"), "propiedad_extra": True})
        with self.assertRaises(ValidationError):
            clinico.desde_datos({**cli_estricto.model_dump(mode="json"), "propiedad_extra": True}, doc_texto)


class CompatibilidadHttpT10Test(unittest.IsolatedAsyncioTestCase):
    async def open_client(self, *, ollama_asistida: bool, collection_demo: bool = False, upload_lots: Path | None = None):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cu04-t10-")))
        doble = OllamaDoble()
        app = create_app(
            temp_root=root / "runs",
            settings_root=root / "prefs",
            ollama_transport=doble,
            ollama_asistida=ollama_asistida,
            collection_demo=collection_demo,
            upload_lots=upload_lots,
        )
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = await stack.enter_async_context(AsyncClient(transport=ASGITransport(app=app), base_url=HOST))
        session = await client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        self.assertEqual(session.status_code, 201, session.text)
        headers = {"Origin": HOST, "Authorization": "Bearer " + session.json()["token"]}
        return client, headers, doble

    async def set_local_model(self, client, headers, model: str):
        prefs = (await client.get("/api/settings/preferences", headers=headers)).json()
        prefs["inference"].update(mode="local", localModel=model)
        response = await client.put("/api/settings/preferences", headers=headers, json=prefs)
        self.assertEqual(response.status_code, 204, response.text)

    async def wait_result(self, client, headers, url: str):
        for _ in range(300):
            state = (await client.get(url, headers=headers)).json()
            if state["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(0.01)
        self.assertIn(state["state"], ("completada", "completada_con_incidencias"), state)
        result = await client.get(url + "/result", headers=headers)
        self.assertEqual(result.status_code, 200, result.text)
        review = await client.get(url + "/review", headers=headers)
        self.assertEqual(review.status_code, 200, review.text)
        return result.json(), review.json()

    async def test_presentacion_historica_pdf_rev_1_0_y_negociacion(self):
        client, headers, _ = await self.open_client(ollama_asistida=False, collection_demo=False)

        # Presentación PDF histórica sin parámetro version.
        legacy = await client.get("/api/presentation", headers=headers)
        self.assertEqual(legacy.status_code, 200)
        legacy_body = legacy.json()
        self.assertEqual(legacy_body["version"], 1)
        self.assertNotIn("schemaVersion", legacy_body)
        self.assertNotIn("text", legacy_body)
        self.assertNotIn("collection", legacy_body)

        # Presentación 1.1 sin colección anunciada y 1.2 con collection=None por defecto.
        p11 = await client.get("/api/presentation?version=1.1", headers=headers)
        self.assertEqual(p11.status_code, 200)
        self.assertEqual(p11.json()["schemaVersion"], "1.1")
        self.assertNotIn("x-cu04-presentation-version", p11.headers)

        p12 = await client.get("/api/presentation?version=1.2", headers=headers)
        self.assertEqual(p12.status_code, 200)
        self.assertEqual(p12.json()["schemaVersion"], "1.2")
        self.assertIsNone(p12.json()["collection"])

        # Versión no soportada rechazada explícitamente.
        bad_ver = await client.get("/api/presentation?version=9.9", headers=headers)
        self.assertEqual(bad_ver.status_code, 422)
        self.assertEqual(bad_ver.json()["detail"]["code"], "presentation_version_unsupported")

        # Ejecución PDF histórica: resultado sin modality/schemaVersion, REV 1.0 y preparación "1".
        started = await client.post("/api/executions", headers=headers, json={
            "exampleId": "seguimiento", "singlePatient": True, "fieldIds": [FIELD],
        })
        self.assertEqual(started.status_code, 202)
        url = started.headers["location"]
        result, review = await self.wait_result(client, headers, url)
        self.assertNotIn("modality", result)
        self.assertNotIn("schemaVersion", result)
        self.assertEqual(review["schemaVersion"], "1.0")
        self.assertEqual(review["reviewedSet"]["schemaVersion"], "1.0")
        self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], "1")
        await client.delete(url, headers=headers)

    async def test_texto_estricto_y_asistido_con_y_sin_pistas_y_coleccion_http(self):
        # 1) Texto estricto -> HTTP 1.1 (pilot -> 1.1, lotes -> 2.1)
        for lots, expected_prep in ((None, "1.1"), (LOTS_DIR, "2.1")):
            with self.subTest(variant="estricto", prep=expected_prep):
                client, headers, doble = await self.open_client(ollama_asistida=False, upload_lots=lots)
                await self.set_local_model(client, headers, doble.modelos[0])
                doble.respuesta = lambda payload: respuesta_sintetica(payload)
                started = await client.post("/api/executions/text", headers=headers, json={
                    "schemaVersion": "1.1", "text": ORIGINAL, "singlePatient": True, "fieldIds": [FIELD],
                })
                self.assertEqual(started.status_code, 202, started.text)
                url = started.headers["location"]
                result, review = await self.wait_result(client, headers, url)
                original = (await client.get(result["textBlocks"][0]["textUrl"], headers=headers)).json()
                self.assertEqual(result["schemaVersion"], "1.1")
                self.assertEqual(original["schemaVersion"], "1.1")
                self.assertEqual(review["schemaVersion"], "1.1")
                self.assertEqual(review["reviewedSet"]["schemaVersion"], "1.1")
                self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], expected_prep)
                await client.delete(url, headers=headers)

        # 2) Texto asistido con pistas -> resultado/REV 1.3 (prep 1.3/2.3), original sigue 1.1
        #    Texto asistido SIN pistas -> conserva versión anterior 1.1 (prep 1.1/2.1)
        for lots, prep_with, prep_without in ((None, "1.3", "1.1"), (LOTS_DIR, "2.3", "2.1")):
            client, headers, doble = await self.open_client(ollama_asistida=True, upload_lots=lots)
            await self.set_local_model(client, headers, doble.modelos[0])

            with self.subTest(variant="asistido_con_pistas", prep=prep_with):
                doble.respuesta = lambda payload: {
                    "done": True, "done_reason": "stop",
                    "message": {"content": json.dumps({"propuestas": [{"valor": DATE, "bloques": ["1"]}]})},
                }
                started = await client.post("/api/executions/text", headers=headers, json={
                    "schemaVersion": "1.1", "text": NOTE, "singlePatient": True, "fieldIds": [FIELD],
                })
                self.assertEqual(started.status_code, 202, started.text)
                url = started.headers["location"]
                result, review = await self.wait_result(client, headers, url)
                original = (await client.get(result["textBlocks"][0]["textUrl"], headers=headers)).json()
                self.assertEqual(original["schemaVersion"], "1.1")
                self.assertEqual(result["schemaVersion"], "1.3")
                self.assertEqual(review["schemaVersion"], "1.3")
                self.assertEqual(review["reviewedSet"]["schemaVersion"], "1.3")
                self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], prep_with)
                self.assertEqual(result["fields"][0]["suggestions"][0]["sourceBlocks"], [{"kind": "texto", "bloque_id": "T1"}])
                await client.delete(url, headers=headers)

            with self.subTest(variant="asistido_sin_pistas", prep=prep_without):
                doble.respuesta = lambda payload: {
                    "done": True, "done_reason": "stop",
                    "message": {"content": '{"propuestas": []}'},
                }
                started = await client.post("/api/executions/text", headers=headers, json={
                    "schemaVersion": "1.1", "text": NOTE, "singlePatient": True, "fieldIds": [FIELD],
                })
                self.assertEqual(started.status_code, 202, started.text)
                url = started.headers["location"]
                result, review = await self.wait_result(client, headers, url)
                original = (await client.get(result["textBlocks"][0]["textUrl"], headers=headers)).json()
                self.assertEqual(original["schemaVersion"], "1.1")
                self.assertEqual(result["schemaVersion"], "1.1")
                self.assertEqual(review["schemaVersion"], "1.1")
                self.assertEqual(review["reviewedSet"]["schemaVersion"], "1.1")
                self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], prep_without)
                self.assertEqual(result["fields"][0]["suggestions"], [])
                await client.delete(url, headers=headers)

        # 3) Colección -> HTTP 1.2 (prep 1.2/2.2), original textual 1.2 y rechazo de versiones incompatibles.
        for lots, expected_prep in ((None, "1.2"), (LOTS_DIR, "2.2")):
            with self.subTest(variant="coleccion", prep=expected_prep):
                client, headers, doble = await self.open_client(
                    ollama_asistida=True, collection_demo=True, upload_lots=lots,
                )
                await self.set_local_model(client, headers, doble.modelos[0])
                doble.respuesta = responder_coleccion
                p11 = await client.get("/api/presentation?version=1.1", headers=headers)
                self.assertEqual(p11.headers.get("x-cu04-presentation-version"), "1.2")
                p12 = await client.get("/api/presentation?version=1.2", headers=headers)
                self.assertEqual(p12.json()["schemaVersion"], "1.2")
                self.assertIsNotNone(p12.json()["collection"])

                # Rechazo de schemaVersion incompatible en texto y colección.
                bad_text = await client.post("/api/executions/text", headers=headers, json={
                    "schemaVersion": "1.2", "text": NOTE, "singlePatient": True, "fieldIds": [FIELD],
                })
                self.assertEqual(bad_text.status_code, 422)
                bad_col = await client.post("/api/executions/sources", headers=headers, files=[
                    ("selection", (None, json.dumps({"schemaVersion": "1.1", "singlePatient": True, "fieldIds": [FIELD]}))),
                    ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                    ("text", (None, json.dumps(NOTE))),
                ])
                self.assertEqual(bad_col.status_code, 422)

                started = await client.post("/api/executions/sources", headers=headers, files=[
                    ("selection", (None, json.dumps({"schemaVersion": "1.2", "singlePatient": True, "fieldIds": [FIELD]}))),
                    ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                    ("text", (None, json.dumps(NOTE))),
                ])
                self.assertEqual(started.status_code, 202, started.text)
                url = started.headers["location"]
                result, review = await self.wait_result(client, headers, url)
                original = (await client.get(result["sources"][1]["url"], headers=headers)).json()
                self.assertEqual(result["schemaVersion"], "1.2")
                self.assertEqual(original["schemaVersion"], "1.2")
                self.assertEqual(review["schemaVersion"], "1.2")
                self.assertEqual(review["reviewedSet"]["schemaVersion"], "1.2")
                self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], expected_prep)
                await client.delete(url, headers=headers)


if __name__ == "__main__":
    unittest.main()
