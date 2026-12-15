"""Recorrido sintético de colección mediante HTTP y el transporte local doble."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pymupdf

from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect

from tests.test_cu04_texto import TextoWebTest
from tests.coleccion_sintetica import DATE, FIELD, FILENAME, NOTE, pdf_fixture, responder


class ColeccionWebBase(TextoWebTest):
    ollama_asistida = True
    async def enviar(self, parts=None, *, headers=None, fields=(FIELD,)):
        selection = {"schemaVersion": "1.2", "singlePatient": True, "fieldIds": list(fields)}
        return await self.client.post("/api/executions/sources", headers=self.headers if headers is None else headers, files=[
            ("selection", (None, json.dumps(selection))),
            *(parts if parts is not None else [
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                ("text", (None, json.dumps(NOTE))),
            ]),
        ])

class ColeccionDesactivadaTest(ColeccionWebBase):
    async def test_capacidad_desactivada_por_defecto(self):
        response = await self.enviar()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "collection_disabled")
        self.assertEqual(self.doble.chats, [])


class ColeccionActivaTest(ColeccionWebBase):
    collection = True

    async def test_presentacion_anuncia_capacidad_configurada(self):
        response = await self.client.get("/api/presentation?version=1.2", headers=self.headers)
        self.assertEqual(response.json()["collection"], {
            "maxNotes": 4, "maxNoteCodePoints": 8000, "maxTotalCodePoints": 8000,
        })

    async def test_revision_conjunta_y_barreras(self):
        self.doble.respuesta = responder
        started = await self.enviar()
        self.assertEqual(started.status_code, 202, started.text)
        url = started.headers["location"]
        for _ in range(200):
            state = (await self.client.get(url, headers=self.headers)).json()
            if state["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertEqual(state["state"], "completada_con_incidencias", state)
        result = (await self.client.get(url + "/result", headers=self.headers)).json()
        self.assertEqual([source["id"] for source in result["sources"]], ["D1", "T1"])
        field, = result["fields"]
        self.assertIsNone(field["value"])
        coverage = field["clinicalResults"][0]["coverage"]
        self.assertFalse(coverage["accredited"])
        self.assertEqual(len(coverage["sent"]), 2)
        self.assertTrue(coverage["sent"][0].startswith("D1/p1/"))
        self.assertEqual(coverage["sent"][1], "T1")
        suggestion, = field["suggestions"]
        self.assertEqual(suggestion["displayValue"], DATE)
        self.assertEqual(suggestion["evidence"], [])
        self.assertEqual([part["kind"] for part in suggestion["sourceBlocks"]], ["pdf", "texto"])
        pdf_context, text_context = suggestion["sourceBlocks"]
        self.assertIn("digitalBox", pdf_context)
        self.assertNotIn("blockBox", pdf_context)
        x0, y0, x1, y1 = pdf_context["digitalBox"]
        self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)
        self.assertEqual(text_context, {"kind": "texto", "bloque_id": "T1"})
        self.assertEqual(len(self.doble.chats), 1)
        self.assertEqual(self.doble.chats[0]["keep_alive"], 0)
        foreign = await self.session()
        for source in result["sources"]:
            self.assertEqual((await self.client.get(source["url"], headers=foreign)).status_code, 404)
        text = await self.client.get(result["sources"][1]["url"], headers=self.headers)
        self.assertEqual(text.json()["text"], NOTE)
        response = await self.client.post(url + "/review/commands", headers=self.headers, json={
            "fieldId": FIELD, "expectedVersion": 0, "kind": "confirm_suggestion",
            "suggestionOrigin": {key: suggestion[key] for key in ("resultId", "mentionId")},
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["review"]["decisions"][0]["displayValue"], DATE)
        for dest in ("csv", "redcap"):
            response = await self.client.post(url + f"/{dest}/preview", headers=self.headers)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["detail"]["code"], "text_review_only")
        research = await self.client.post(url + "/research-csv/preview", headers=self.headers,
                                          json={"expectedVersion": 1})
        self.assertEqual(research.status_code, 200, research.text)
        download = await self.client.post(url + "/research-csv/download", headers=self.headers,
                                          json={"previewId": research.json()["previewId"]})
        self.assertEqual(download.status_code, 200, download.text)
        self.assertEqual(download.text, research.json()["csv"])
        self.assertIn(f"{FIELD},{DATE},,accepted,", download.text)
        self.assertNotIn(NOTE, download.text)
        self.assertNotIn(FILENAME, download.text)
        await self.client.delete(url, headers=self.headers)
        for source in result["sources"]:
            self.assertEqual((await self.client.get(source["url"], headers=self.headers)).status_code, 404)
        self.assertFalse(list((self.root / "runs").glob("run-*")))

    async def test_sugerencia_con_ambos_ordenes_de_fuentes(self):
        self.doble.respuesta = responder
        ordered_sources = (
            ("pdf-texto", [
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                ("text", (None, json.dumps(NOTE))),
            ]),
            ("texto-pdf", [
                ("text", (None, json.dumps(NOTE))),
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
            ]),
        )
        for order, parts in ordered_sources:
            with self.subTest(order=order):
                started = await self.enviar(parts)
                self.assertEqual(started.status_code, 202, started.text)
                url = started.headers["location"]
                for _ in range(200):
                    state = (await self.client.get(url, headers=self.headers)).json()
                    if state["state"] not in ("recibida", "en_curso"):
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(state["state"], "completada_con_incidencias", state)
                result = (await self.client.get(url + "/result", headers=self.headers)).json()
                self.assertEqual([(source["id"], source["kind"]) for source in result["sources"]],
                                 [("D1", "pdf"), ("T1", "texto")] if order == "pdf-texto" else
                                 [("T1", "texto"), ("D1", "pdf")])
                field, = result["fields"]
                suggestion, = field["suggestions"]
                self.assertEqual(suggestion["displayValue"], DATE)
                self.assertEqual({source["kind"] for source in suggestion["sourceBlocks"]}, {"pdf", "texto"})
                restored = {source["kind"]: source for source in suggestion["sourceBlocks"]}
                self.assertEqual(restored["pdf"]["documento_id"], "D1")
                self.assertEqual(restored["texto"]["bloque_id"], "T1")
                await self.client.delete(url, headers=self.headers)

    async def test_doble_rechaza_salto_final_sin_alterar_la_nota(self):
        self.doble.respuesta = responder
        started = await self.enviar([
            ("files", (FILENAME, pdf_fixture(), "application/pdf")),
            ("text", (None, json.dumps(NOTE + "\n"))),
        ])
        self.assertEqual(started.status_code, 202, started.text)
        url = started.headers["location"]
        for _ in range(200):
            state = (await self.client.get(url, headers=self.headers)).json()
            if state["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertEqual(state["state"], "completada_con_incidencias", state)
        result = (await self.client.get(url + "/result", headers=self.headers)).json()
        self.assertEqual(result["fields"][0]["suggestions"], [])
        self.assertIn("ollama_response_invalid", [issue["code"] for issue in result["issues"]])
        original = await self.client.get(result["sources"][1]["url"], headers=self.headers)
        self.assertEqual(original.json()["text"], NOTE + "\n")

    async def test_rechaza_nota_como_archivo(self):
        with patch("starlette.formparsers.SpooledTemporaryFile") as spool:
            response = await self.enviar([("text", ("canario.txt", NOTE, "text/plain"))])
        spool.assert_not_called()
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(NOTE, response.text)
        self.assertEqual(self.doble.chats, [])

    async def test_longitud_real_invalida_libera_la_reserva(self):
        for size in (1, 200):
            response = await self.client.post("/api/executions/sources", headers={
                **self.headers, "Content-Type": "multipart/form-data; boundary=a", "Content-Length": str(size),
            }, content=b"--a--\r\n")
            self.assertEqual(response.status_code, 413)
        self.doble.respuesta = responder
        self.assertEqual((await self.enviar()).status_code, 202)

    async def test_origen_y_nube_bloquean_antes_de_generar(self):
        foreign = await self.enviar(headers={**self.headers, "Origin": "http://127.0.0.1:7654"})
        self.assertEqual(foreign.status_code, 403)
        self.doble.estado_cloud = {"cloud": {"disabled": False}}
        blocked = await self.enviar()
        self.assertEqual(blocked.status_code, 503)
        self.assertEqual(blocked.json()["detail"]["code"], "ollama_cloud_enabled")
        self.assertEqual(self.doble.chats, [])

    async def test_limites_unicode_y_recepcion_rechazan_antes_de_generar(self):
        for parts in (
            [("text", (None, json.dumps("😀" * 8001))), ("text", (None, '"nota"'))],
            [("text", (None, json.dumps("😀" * 4001))) for _ in range(2)],
            [("text", (None, '"nota"')) for _ in range(5)],
        ):
            with self.subTest(count=len(parts)):
                self.assertEqual((await self.enviar(parts)).status_code, 413)
        self.assertEqual(self.doble.chats, [])
        self.assertFalse(list((self.root / "runs").glob("run-*")))

    async def test_coleccion_solo_texto_orden_y_rechazo_de_alias(self):
        def respuesta(payload):
            data = json.loads(payload["messages"][1]["content"])
            self.assertEqual([group["bloques"] for group in data["paginas"]], [
                [["1", "😀 Primera nota"]], [["2", "Segunda nota"]],
            ])
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
                "propuestas": [{"valor": DATE, "bloques": ["99"]}],
            })}}

        self.doble.respuesta = respuesta
        started = await self.enviar([
            ("text", (None, json.dumps("😀 Primera nota"))),
            ("text", (None, json.dumps("Segunda nota"))),
        ])
        self.assertEqual(started.status_code, 202, started.text)
        url = started.headers["location"]
        for _ in range(200):
            state = (await self.client.get(url, headers=self.headers)).json()
            if state["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertEqual(state["state"], "completada_con_incidencias", state)
        result = (await self.client.get(url + "/result", headers=self.headers)).json()
        self.assertEqual([source["id"] for source in result["sources"]], ["T1", "T2"])
        self.assertEqual(result["fields"][0]["suggestions"], [])
        self.assertIn("sugerencia_bloque_no_resuelto", [issue["code"] for issue in result["issues"]])
        self.assertEqual(len(self.doble.chats), 1)
        self.assertFalse(list((self.root / "runs").glob("run-*")))

    async def test_orden_intercalado_y_nombres_pdf_repetidos(self):
        def respuesta(payload):
            data = json.loads(payload["messages"][1]["content"])
            self.assertEqual([group["bloques"][0][0] for group in data["paginas"]], ["1", "2", "3", "4"])
            self.assertEqual(data["paginas"][1]["bloques"][0][1], NOTE)
            self.assertEqual(data["paginas"][3]["bloques"][0][1], "😀 Segunda nota")
            return {"done": True, "done_reason": "stop", "message": {"content": '{"propuestas": []}'}}

        self.doble.respuesta = respuesta
        with self.assertLogs("cu04", level="INFO") as logs:
            started = await self.enviar([
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                ("text", (None, json.dumps(NOTE))),
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                ("text", (None, json.dumps("😀 Segunda nota"))),
            ])
            self.assertEqual(started.status_code, 202, started.text)
            url = started.headers["location"]
            for _ in range(200):
                state = (await self.client.get(url, headers=self.headers)).json()
                if state["state"] not in ("recibida", "en_curso"):
                    break
                await asyncio.sleep(.01)
        self.assertNotIn(NOTE, "\n".join(logs.output))
        self.assertNotIn(FILENAME, "\n".join(logs.output))
        self.assertEqual(state["state"], "completada_con_incidencias", state)
        result = (await self.client.get(url + "/result", headers=self.headers)).json()
        self.assertEqual([(source["order"], source["id"]) for source in result["sources"]],
                         [(1, "D1"), (2, "T1"), (3, "D2"), (4, "T2")])
        self.assertEqual(result["fields"][0]["clinicalState"], "ambiguo_o_insuficiente")
        self.assertEqual(result["fields"][0]["clinicalResults"][0]["coverage"]["sent"][-1], "T2")
        self.assertEqual(len(self.doble.chats), 1)

    async def test_reserva_y_revocacion_con_motor_en_vuelo(self):
        started = Event()
        release = Event()

        def slow(payload):
            started.set()
            if not release.wait(5):
                raise TimeoutError
            return responder(payload)

        self.doble.respuesta = slow
        try:
            response = await self.enviar()
            self.assertEqual(response.status_code, 202)
            url = response.headers["location"]
            self.assertTrue(await asyncio.to_thread(started.wait, 3))
            self.assertEqual((await self.enviar(headers=await self.session())).status_code, 409)
            self.assertEqual((await self.client.delete(url, headers=self.headers)).status_code, 204)
            self.assertEqual((await self.enviar()).status_code, 409)
            for path in ("/documents/D1", "/text-blocks/T1", "/result", "/review"):
                self.assertEqual((await self.client.get(url + path, headers=self.headers)).status_code, 404)
        finally:
            release.set()
        self.doble.respuesta = responder
        for _ in range(100):
            response = await self.enviar()
            if response.status_code != 409:
                break
            await asyncio.sleep(.01)
        self.assertEqual(response.status_code, 202)
        self.assertNotEqual(response.headers["location"], url)
        self.assertEqual((await self.client.get(url + "/result", headers=self.headers)).status_code, 404)

    async def test_presupuesto_documental_conjunto_se_rechaza_sin_llamadas(self):
        started = await self.enviar([
            ("files", (FILENAME, pdf_fixture(), "application/pdf")),
            ("text", (None, json.dumps("😀" * 8000))),
        ])
        self.assertEqual(started.status_code, 202, started.text)
        url = started.headers["location"]
        for _ in range(200):
            state = (await self.client.get(url, headers=self.headers)).json()
            if state["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertEqual(state["state"], "bloqueada", state)
        self.assertEqual(state["issue"]["code"], "collection_exceeds_inference_budget")
        self.assertEqual(self.doble.chats, [])


class ColeccionParcialTest(ColeccionWebBase):
    collection = True
    motor_limit = 8

    @staticmethod
    def pdf(*paginas):
        with pymupdf.open() as documento:
            for pagina in paginas:
                documento.new_page().insert_text((50, 50), pagina)
            return documento.tobytes()

    async def terminar(self, response):
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        async with asyncio.timeout(5):
            while (estado := (await self.client.get(url, headers=self.headers)).json())["state"] in ("recibida", "en_curso"):
                await asyncio.sleep(.01)
        return url, estado

    async def test_presupuesto_por_rondas_conserva_prefijos_y_propuestas_independientes(self):
        def respuesta(payload):
            data = json.loads(payload["messages"][1]["content"])
            if data["variable"]["id"] == "tipo_de_tratamiento1":
                return {"done": True, "done_reason": "stop", "message": {"content": "respuesta inválida"}}
            propuestas = []
            if data["variable"]["id"] == FIELD:
                propuestas = [
                    {"valor": DATE, "bloques": ["2", "4"]},
                    {"valor": "01/01/2025", "bloques": ["99"]},
                ]
            return {"done": True, "done_reason": "length", "message": {
                "content": json.dumps({"propuestas": propuestas}),
            }}

        self.doble.respuesta = respuesta
        partes = [
            ("files", ("repetido.pdf", self.pdf("ABC", "DEFGH", "I"), "application/pdf")),
            ("text", (None, json.dumps("😀B"))),
            ("files", ("repetido.pdf", self.pdf("CD", "E"), "application/pdf")),
        ]
        url, estado = await self.terminar(await self.enviar(
            partes, fields=(FIELD, "tipo_de_tratamiento1", "tipo_tumor1"),
        ))
        self.assertEqual(estado["state"], "completada_con_incidencias", estado)
        self.assertEqual(len(self.doble.chats), 3)
        for llamada in self.doble.chats:
            request = json.loads(llamada["messages"][1]["content"])
            self.assertEqual([bloque for grupo in request["paginas"] for bloque in grupo["bloques"]],
                             [["1", "ABC"], ["2", "😀B"], ["3", "CD"], ["4", "E"]])
        resultado = (await self.client.get(url + "/result", headers=self.headers)).json()
        campos = {c["id"]: c for c in resultado["fields"]}
        for campo in campos.values():
            self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
            self.assertIsNone(campo["value"])
        fecha = campos[FIELD]
        cobertura = fecha["clinicalResults"][0]["coverage"]
        self.assertFalse(cobertura["accredited"])
        self.assertEqual(cobertura["outcome"], "truncada")
        self.assertEqual([ref.split("/")[0] for ref in cobertura["sent"]], ["D1", "T1", "D2", "D2"])
        sugerencia, = fecha["suggestions"]
        self.assertEqual(sugerencia["displayValue"], DATE)
        self.assertEqual(sugerencia["sourceBlocks"][0]["bloque_id"], "T1")
        self.assertEqual(sugerencia["sourceBlocks"][1]["documento_id"], "D2")
        self.assertEqual(sugerencia["sourceBlocks"][1]["pagina"], 2)
        for campo in ("tipo_de_tratamiento1", "tipo_tumor1"):
            self.assertEqual(campos[campo]["suggestions"], [])
        [incidencia] = [i for i in resultado["issues"] if i["code"] == "collection_context_omitted"]
        self.assertIn("D1", incidencia["message"])
        self.assertIn("2 de 3", incidencia["message"])

    async def test_omite_una_nota_entera_y_preserva_su_original(self):
        self.doble.respuesta = lambda _: {"done": True, "done_reason": "stop", "message": {"content": '{"propuestas": []}'}}
        notas = ["😀" * 9, "😀" * 8]
        partes = [("text", (None, json.dumps(nota))) for nota in notas]
        url, estado = await self.terminar(await self.enviar(partes))
        self.assertEqual(estado["state"], "completada_con_incidencias", estado)
        resultado = (await self.client.get(url + "/result", headers=self.headers)).json()
        campo, = resultado["fields"]
        self.assertEqual(campo["clinicalResults"][0]["coverage"]["sent"], ["T2"])
        self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
        [incidencia] = [i for i in resultado["issues"] if i["code"] == "collection_context_omitted"]
        self.assertIn("T1", incidencia["message"])
        self.assertIn("1 de 1", incidencia["message"])
        original = await self.client.get(resultado["sources"][0]["url"], headers=self.headers)
        self.assertEqual(original.json()["text"], notas[0])

    async def test_bloquea_si_no_cabe_ningun_bloque(self):
        partes = [("text", (None, json.dumps("😀" * largo))) for largo in (9, 10)]
        _, estado = await self.terminar(await self.enviar(partes))
        self.assertEqual(estado["state"], "bloqueada")
        self.assertEqual(estado["issue"]["code"], "collection_exceeds_inference_budget")
        self.assertEqual(self.doble.chats, [])


class ColeccionMultipartCleanupTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.files = []

        class TrackedSpool(tempfile.SpooledTemporaryFile):
            def __init__(inner, *args, **kwargs):
                super().__init__(*args, **kwargs)
                inner.close_called = False
                self.files.append(inner)

            def close(inner):
                inner.close_called = True
                super().close()

        self.tracked_spool = TrackedSpool

    async def parse(self, *, text=b"note", failure=None):
        from src.cu04.web.uploads import CollectionMultipart

        boundary = b"collection-boundary"
        prefix = (
            b"--" + boundary + b"\r\nContent-Disposition: form-data; name=\"selection\"\r\n\r\n{}\r\n"
            b"--" + boundary + b"\r\nContent-Disposition: form-data; name=\"files\"; filename=\"f.pdf\"\r\n"
            b"Content-Type: application/pdf\r\n\r\nsynthetic-pdf\r\n"
            b"--" + boundary + b"\r\nContent-Disposition: form-data; name=\"text\"\r\n\r\n"
        )
        body = prefix + text + b"\r\n--" + boundary + b"--\r\n"

        async def chunks():
            if failure in ("disconnect", "cancel"):
                yield prefix
                if failure == "disconnect":
                    raise ClientDisconnect
                raise asyncio.CancelledError
            yield body

        parser = CollectionMultipart(Headers({"content-type": f"multipart/form-data; boundary={boundary.decode()}"}),
                                     chunks(), text_bytes=2 if failure == "size" else 100,
                                     maximum=1024)
        with patch("starlette.formparsers.SpooledTemporaryFile", self.tracked_spool):
            return await parser.parse()

    async def test_cierra_fuentes_abiertas_si_excede_tamano(self):
        from src.cu04.web.uploads import UploadSizeError

        with self.assertRaises(UploadSizeError):
            await self.parse(text=b"too long", failure="size")
        self.assertTrue(self.files)
        self.assertTrue(all(item.close_called for item in self.files))

    async def test_cierra_fuentes_abiertas_si_utf8_es_invalido(self):
        with self.assertRaises(UnicodeDecodeError):
            await self.parse(text=b"\xff")
        self.assertTrue(self.files)
        self.assertTrue(all(item.close_called for item in self.files))

    async def test_cierra_fuentes_abiertas_si_se_desconecta(self):
        with self.assertRaises(ClientDisconnect):
            await self.parse(failure="disconnect")
        self.assertTrue(self.files)
        self.assertTrue(all(item.close_called for item in self.files))

    async def test_cierra_fuentes_abiertas_si_se_cancela(self):
        with self.assertRaises(asyncio.CancelledError):
            await self.parse(failure="cancel")
        self.assertTrue(self.files)
        self.assertTrue(all(item.close_called for item in self.files))


class ColeccionContractsTest(unittest.TestCase):
    def test_roundtrip_y_versiones_de_preparacion(self):
        from pathlib import Path
        from pydantic import ValidationError

        from src.cu04 import rcp
        from src.cu04.config import load_config
        from src.cu04.contracts import clinico, documental, preparacion
        from src.cu04.contracts.integridad_documental import ErrorIntegridad

        doc = documental.desde_datos({
            "esquema": "DOC-001", "version_esquema": "1.2", "modalidad": "coleccion",
            "id": "coleccion-sintetica", "estado_global": "procesado_sin_incidencias_detectadas",
            "fuentes": [{"tipo": "texto", "orden": i, "bloque": {
                "id": f"T{i}", "orden": i, "contenido": NOTE,
            }} for i in (1, 2)], "incidencias": [],
        })
        self.assertEqual(documental.desde_json(documental.a_json(doc)), doc)
        root = Path(__file__).resolve().parents[1]
        pilot = load_config(root / "tests/fixtures/onco_309_342_367.json")
        for configuration, version in ((pilot, "1.2"), (load_config(root / "config/lotes", piloto=pilot), "2.2")):
            with self.subTest(version=version):
                definition = next(rule["rule_ref"] for rule in configuration["fields"] if rule["id"] == FIELD)
                data = {
                    "esquema": "CLI-001", "version_esquema": "1.3", "modalidad": "coleccion",
                    "entrada_documental_id": doc.id, "resultados": [{
                        "id": "C1", "variable_id": FIELD, "definicion_ref": definition,
                        "estado": "ambiguo_o_insuficiente", "motivo": "Cobertura no acreditada",
                        "cobertura": {"bloques_enviados": [{"tipo": "texto", "referencia": {"bloque_id": "T1"}}]},
                        "pistas_revision": [{"id": "M1", "valor": DATE, "polaridad": "indeterminada",
                                             "sujeto": "no_determinado", "bloques": [
                                                 {"tipo": "texto", "referencia": {"bloque_id": "T1"}},
                                             ]}],
                    }],
                }
                delivery = clinico.desde_datos(data, doc)
                self.assertEqual(clinico.desde_json(clinico.a_json(delivery), doc), delivery)
                selected = frozenset({FIELD})
                prepared, _ = rcp.preparar(doc, delivery, configuration, field_ids=selected)
                self.assertEqual(prepared.version_esquema, version)
                self.assertEqual(rcp.verificar_preparacion(preparacion.a_json(prepared), doc, delivery,
                                                          configuration, field_ids=selected), prepared)
                with self.assertRaises(ValidationError):
                    preparacion.deserializar_datos({**prepared.model_dump(), "version_esquema": "1"}, delivery)
                data["resultados"][0]["pistas_revision"][0]["bloques"][0]["referencia"]["bloque_id"] = "T2"
                with self.assertRaises(ErrorIntegridad):
                    clinico.desde_datos(data, doc)
