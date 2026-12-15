"""#68 mediante HTTP con PDF sintéticos y un doble del daemon local."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pymupdf
from httpx import ASGITransport, AsyncClient

from src.cu04.web import create_app
from src.ocr_benchmark.engines import Engine
from src.ocr_benchmark.pdf import Block, EngineError, Extraction
from tests.test_cu04_ollama import HOST, OllamaDoble

UPLOAD = "/api/executions/uploads"
TUMOR = "tipo_tumor1"
TREATMENT = "tipo_de_tratamiento1"
FOLLOWUP = "fecha_ultimo_seguimiento_l"
FIXTURES = Path(__file__).parent / "fixtures"
FOLLOWUP_TEXT = "El último seguimiento de la primera línea fue el 12/05/2024."
CONSULTATION_TEXT = "Última consulta el 12/05/2024."


def scanned_engine(last_line, source="pp-ocrv6"):
    lines = ("Tipo de tumor: Sólido.", "Recibió quimioterapia.", last_line)
    return Engine(lambda *_: Extraction(tuple(
        Block(line, (.10, .10 + i * .05, .70, .13 + i * .05), source, str(i))
        for i, line in enumerate(lines)
    )), {"device": "cpu"})


def scanned_response(payload):
    reply = respuesta_tumor(payload)
    request = json.loads(payload["messages"][1]["content"])
    variable = request["variable"]["id"]
    if variable == TUMOR:
        return reply
    result = json.loads(reply["message"]["content"])
    for block in request["bloques"]:
        text = block["texto"]
        if variable == TREATMENT and text.startswith("Recibió quimioterapia"):
            value, role = "Quimioterapia", "candidato"
        elif variable == FOLLOWUP and "seguimiento de la primera línea" in text:
            value, role = "12/05/2024", "candidato"
        elif variable == FOLLOWUP and "Última consulta" in text:
            value, role = None, "contextual"
        else:
            continue
        result["menciones"].append({
            "id": f"M{len(result['menciones']) + 1}", "rol": role, "sujeto": "paciente",
            "polaridad": "afirmada", "valor": value,
            "evidencias": [{"referencia": block["referencia"], "fragmento": text,
                            "aporta": ["mencion"]}],
        })
    if variable == FOLLOWUP and result["menciones"] and all(
        item["rol"] == "contextual" for item in result["menciones"]
    ):
        result["motivo_contextual"] = "La consulta carece de vínculo con la primera línea."
    reply["message"]["content"] = json.dumps(result)
    return reply


def pdf_sintetico(texto, *, pagina=1, paginas=None):
    with pymupdf.open() as pdf:
        for i in range(1, (paginas or pagina) + 1):
            hoja = pdf.new_page()
            if i == pagina:
                hoja.insert_text((50, 50), texto)
        return pdf.tobytes()


def respuesta_tumor(payload):
    datos = json.loads(payload["messages"][1]["content"])
    bloques = datos["bloques"]
    contenido = {
        "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
        "bloques_evaluados": [b["referencia"] for b in bloques],
        "menciones": [
            {"id": f"M{i}", "rol": "candidato", "sujeto": "paciente", "polaridad": "afirmada",
             "valor": "Sólido",
             "evidencias": [{"referencia": b["referencia"], "fragmento": b["texto"], "aporta": ["mencion"]}]}
            for i, b in enumerate(bloques, 1)
            if datos["variable"]["id"] == TUMOR and b["texto"].startswith("Tipo de tumor:")
        ],
    }
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}


class UploadTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.now = 0
        self.ollama = OllamaDoble()
        app = create_app(temp_root=self.root / "runs", settings_root=self.root / "prefs",
                         ollama_transport=self.ollama, ollama_asistida=False, clock=lambda: self.now)
        await stack.enter_async_context(app.router.lifespan_context(app))
        self.client = await stack.enter_async_context(AsyncClient(transport=ASGITransport(app=app), base_url=HOST))
        self.owner = await self.session()

    async def session(self):
        response = await self.client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        return {"Origin": HOST, "Authorization": "Bearer " + response.json()["token"]}

    async def mode(self, mode="local"):
        path = "/api/settings/preferences"
        config = (await self.client.get(path, headers=self.owner)).json()
        config["inference"].update(mode=mode, localModel="clinico:8b")
        self.assertEqual((await self.client.put(path, headers=self.owner, json=config)).status_code, 204)

    async def upload(self, *files, **metadata):
        return await self.client.post(
            UPLOAD, headers=self.owner,
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": [TUMOR], **metadata})},
            files=[("files", (name, data, "application/pdf")) for name, data in files],
        )

    async def complete(self, response):
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        for _ in range(200):
            status = (await self.client.get(url, headers=self.owner)).json()
            if status["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(.01)
        self.assertIn(status["state"], ("completada", "completada_con_incidencias"), status)
        result = await self.client.get(url + "/result", headers=self.owner)
        self.assertEqual(result.status_code, 200, result.text)
        return url, status, result.json()

    async def test_duplicate_names_keep_evidence_and_valid_independent_results(self):
        await self.mode()
        self.ollama.respuesta = respuesta_tumor
        first = pdf_sintetico("Tipo de tumor: Sólido.")
        second = pdf_sintetico("Tipo de tumor: Sólido.", pagina=2)
        url, status, result = await self.complete(await self.upload(
            ("../../informe.pdf", first), ("roto.pdf", b"texto"), ("informe.pdf", second),
        ))
        self.assertEqual(status["state"], "completada_con_incidencias")
        self.assertEqual([(d["id"], d["filename"]) for d in result["documents"]],
                         [("D1", "informe.pdf"), ("D3", "informe.pdf")])
        self.assertEqual([(i["documentId"], i["filename"]) for i in result["issues"]], [("D2", "roto.pdf")])
        field, = result["fields"]
        self.assertEqual((field["id"], field["value"], field["clinicalState"]), (TUMOR, 1, "respaldado"))
        self.assertEqual([(e["documento_id"], e["pagina"], e["bloque_id"]) for e in field["evidence"]],
                         [("D1", 1, "B1"), ("D3", 2, "B1")])
        chat, = self.ollama.chats
        self.assertEqual(chat["model"], "clinico:8b")
        self.assertEqual(json.loads(chat["messages"][1]["content"])["variable"]["id"], TUMOR)
        self.assertNotIn("informe.pdf", json.dumps(chat))
        self.assertNotIn("..", json.dumps(result))
        other = await self.session()
        for doc, contents in zip(result["documents"], (first, second), strict=True):
            pdf = await self.client.get(doc["pdfUrl"], headers=self.owner)
            self.assertEqual(pdf.content, contents)
            self.assertEqual(pdf.headers["cache-control"], "no-store")
            self.assertEqual((await self.client.get(doc["pdfUrl"], headers=other)).status_code, 404)
        self.assertEqual((await self.client.get(url + "/documents/D2", headers=self.owner)).status_code, 404)
        self.assertEqual((await self.client.delete(url, headers=self.owner)).status_code, 204)
        self.assertFalse(list((self.root / "runs").glob("run-*")))
        self.assertEqual((await self.client.get(url + "/documents/D1", headers=self.owner)).status_code, 404)
        self.assertTrue((self.root / "prefs" / "preferences.json").exists())

    async def test_both_raster_fixtures_use_selected_model_and_keep_original(self):
        await self.mode()
        self.ollama.respuesta = scanned_response
        for case, text, expected in (("seguimiento", FOLLOWUP_TEXT, "12/05/2024"),
                                     ("consulta", CONSULTATION_TEXT, None)):
            with self.subTest(case=case):
                filename = f"onco_escaneado_{case}.pdf"
                pdf = (FIXTURES / filename).read_bytes()
                with patch("src.cu04.doc._OCRLocal._paddle", return_value=scanned_engine(text)):
                    url, _, result = await self.complete(await self.upload(
                        (filename, pdf), fieldIds=[TUMOR, TREATMENT, FOLLOWUP],
                    ))
                [document] = result["documents"]
                original = await self.client.get(document["pdfUrl"], headers=self.owner)
                await self.client.delete(url, headers=self.owner)
                self.assertEqual(original.content, pdf)
                fields = {f["id"]: f for f in result["fields"]}
                self.assertEqual(fields[TUMOR]["value"], 1)
                self.assertEqual(fields[TREATMENT]["value"], [2])
                date = fields[FOLLOWUP]
                self.assertEqual(date["value"], expected)
                self.assertEqual(date["clinicalState"], "respaldado" if expected else "ambiguo_o_insuficiente")
                [mention] = date["clinicalResults"][0]["mentions"]
                [quote] = mention["evidence"]
                self.assertEqual((quote["documento_id"], quote["pagina"], quote["bloque_id"],
                                  quote["fragmento"], quote["readingSource"]), ("D1", 1, "B3", text, "ocr"))
                self.assertEqual(quote["ocrBox"], [.10, .20, .70, .23])
        self.assertEqual([chat["model"] for chat in self.ollama.chats], ["clinico:8b"] * 6)

    async def test_ocr_quote_with_partial_text_or_invalid_box_keeps_only_the_source(self):
        await self.mode()

        def partial_quote(payload):
            response = scanned_response(payload)
            body = json.loads(response["message"]["content"])
            if body["variable_id"] == TUMOR:
                body["menciones"][0]["evidencias"][0]["fragmento"] = "Sólido"
            response["message"]["content"] = json.dumps(body)
            return response

        self.ollama.respuesta = partial_quote
        blocks = (
            Block("Tipo de tumor: Sólido.", (.1, .1, .8, .2), "pp-ocrv6"),
            Block(FOLLOWUP_TEXT, (.1, .3, .8, .4), "pp-ocrv6", localized=False),
        )
        scan = Engine(lambda *_: Extraction(blocks), {})
        filename = "onco_escaneado_seguimiento.pdf"
        with patch("src.cu04.doc._OCRLocal._paddle", return_value=scan):
            _, _, result = await self.complete(await self.upload(
                (filename, (FIXTURES / filename).read_bytes()), fieldIds=[TUMOR, FOLLOWUP],
            ))
        for field, fragment in zip(result["fields"], ("Sólido", FOLLOWUP_TEXT), strict=True):
            [quote] = field["evidence"]
            self.assertEqual((quote["readingSource"], quote["pagina"], quote["fragmento"]), ("ocr", 1, fragment))
            self.assertNotIn("ocrBox", quote)

    async def test_referencia_parcial_en_pagina_mixta_conserva_caja_del_bloque(self):
        await self.mode()

        def respuesta(payload):
            reply = respuesta_tumor(payload)
            body = json.loads(reply["message"]["content"])
            body["menciones"][0]["evidencias"][0]["fragmento"] = "Sólido"
            reply["message"]["content"] = json.dumps(body)
            return reply

        self.ollama.respuesta = respuesta
        with pymupdf.open(stream=pdf_sintetico("Tipo de tumor: Sólido."), filetype="pdf") as doc:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
            pix.clear_with(123)
            doc[0].insert_image(pymupdf.Rect(100, 100, 200, 200), pixmap=pix)
            archivo = doc.tobytes()
        with patch("src.cu04.doc._OCRLocal.leer", return_value=(Extraction(()), [], False)) as ocr:
            _, _, result = await self.complete(await self.upload(("mixto.pdf", archivo)))
        ocr.assert_called_once()
        [field] = result["fields"]
        [quote] = field["evidence"]
        self.assertEqual(quote["fragmento"], "Sólido")
        self.assertNotIn("digitalBox", quote)
        x0, y0, x1, y1 = quote["blockBox"]
        self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)

    async def test_mixed_upload_preserves_digital_result_and_ocr_incidents(self):
        await self.mode()
        self.ollama.respuesta = scanned_response
        with patch("src.cu04.doc._OCRLocal._paddle",
                   side_effect=EngineError("Tiempo límite del proceso Paddle superado", fatal=True)), \
             patch("src.cu04.doc._OCRLocal._tesseract", side_effect=[
                 scanned_engine(CONSULTATION_TEXT, "tesseract"), EngineError("Tesseract terminó con un error"),
             ]):
            _, status, result = await self.complete(await self.upload(
                ("digital.pdf", pdf_sintetico("Tipo de tumor: Sólido.", pagina=2)),
                ("seguimiento.pdf", (FIXTURES / "onco_escaneado_seguimiento.pdf").read_bytes()),
                ("consulta.pdf", (FIXTURES / "onco_escaneado_consulta.pdf").read_bytes()),
                fieldIds=[TUMOR, FOLLOWUP],
            ))
        self.assertEqual(status["state"], "completada_con_incidencias")
        self.assertEqual([doc["id"] for doc in result["documents"]], ["D1", "D2", "D3"])
        self.assertEqual([(i["documentId"], i["page"]) for i in result["issues"]],
                         [("D2", 1), ("D3", 1), ("D3", 1)])
        self.assertIn("contingencia OCR Tesseract", result["issues"][0]["effect"])
        self.assertIn("Sin texto recuperado", result["issues"][1]["effect"])
        tumor, date = result["fields"]
        self.assertEqual((tumor["value"], tumor["clinicalState"]), (1, "respaldado"))
        self.assertEqual([(e["documento_id"], e["pagina"]) for e in tumor["evidence"]],
                         [("D1", 2), ("D2", 1)])
        self.assertEqual((date["value"], date["clinicalState"]), (None, "ambiguo_o_insuficiente"))
        self.assertEqual(date["clinicalResults"][0]["coverage"]["documentIds"], ["D1", "D2"])

    async def test_authentication_and_origin_precede_body(self):
        async def unconsumed():
            self.fail("Se consumió una carga sin autorización")
            yield b""
        for headers, status in (
            ({"Origin": HOST}, 401),
            ({**self.owner, "Origin": "http://example.invalid"}, 403),
            ({**self.owner, "Host": "example.invalid"}, 403),
        ):
            response = await self.client.post(UPLOAD, headers=headers, content=unconsumed())
            self.assertEqual(response.status_code, status)

    async def test_admission_blocks_rules_api_and_unverified_ollama(self):
        file = ("ejemplo.pdf", pdf_sintetico("Documento sintético."))
        for mode, cloud, error in (
            ("rules", True, "local_model_required"),
            ("api", True, "ollama_unsupported"),
            ("local", False, "ollama_cloud_enabled"),
            ("local", "true", "ollama_cloud_unverified"),
        ):
            await self.mode(mode)
            self.ollama.estado_cloud = {"cloud": {"disabled": cloud}}
            response = await self.upload(file)
            self.assertIn(response.status_code, (422, 503), response.text)
            self.assertEqual(response.json()["detail"]["code"], error)
        self.assertFalse(self.ollama.chats)
        self.assertFalse(list((self.root / "runs").glob("run-*")))

    async def test_invalid_selection_and_count(self):
        await self.mode()
        file = ("ejemplo.pdf", pdf_sintetico("Documento sintético."))
        for metadata, error in (
            ({"singlePatient": False}, "single_patient_required"),
            ({"singlePatient": 1}, "single_patient_required"),
            ({"fieldIds": []}, "invalid_fields"),
            ({"fieldIds": [TUMOR, TUMOR]}, "invalid_fields"),
            ({"path": "/tmp/informe.pdf"}, "invalid_input"),
        ):
            response = await self.upload(file, **metadata)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["detail"]["code"], error)
        response = await self.upload(*([file] * 9))
        self.assertEqual(response.status_code, 413, response.text)
        self.assertFalse(self.ollama.chats)

    async def test_limits_and_expiry_keep_valid_pdf_and_settings(self):
        await self.mode()
        valid = ("valido.pdf", pdf_sintetico("Documento sintético."))
        for length in ("0", str(51 * 1024 * 1024)):
            response = await self.client.post(UPLOAD, headers={**self.owner, "Content-Length": length})
            self.assertEqual(response.status_code, 413)
        mismatch = await self.client.post(UPLOAD, headers={
            **self.owner, "Content-Length": "1", "Content-Type": "multipart/form-data; boundary=cu04",
        }, content=b"--cu04--\r\n")
        self.assertEqual(mismatch.status_code, 413)
        _, _, result = await self.complete(await self.upload(
            ("demasiadas.pdf", pdf_sintetico("Demasiadas páginas.", paginas=51)),
            ("grande.pdf", b"x" * (20 * 1024 * 1024 + 1)), ("vacio.pdf", b""), valid,
        ))
        self.assertEqual([d["id"] for d in result["documents"]], ["D4"])
        self.assertEqual([i["documentId"] for i in result["issues"]], ["D1", "D2", "D3"])
        self.assertEqual(result["fields"][0]["clinicalState"], "ambiguo_o_insuficiente")
        self.now = 31 * 60
        self.assertEqual((await self.client.get(result["documents"][0]["pdfUrl"], headers=self.owner)).status_code, 401)
        self.assertFalse(list((self.root / "runs").glob("run-*")))
        self.assertTrue((self.root / "prefs" / "preferences.json").exists())

    async def test_reports_distinct_file_failures_and_maximum_total_pages(self):
        await self.mode()
        with pymupdf.open() as pdf:
            pdf.new_page()
            protected = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256,
                                    owner_pw="sintetica", user_pw="sintetica")
        fifty_pages = pdf_sintetico("Marcador sintético.", paginas=50)
        _, _, result = await self.complete(await self.upload(
            ("protegido.pdf", protected), ("truncado.pdf", b"%PDF-1.6\nTRUNCADO SINTETICO"),
            ("uno.pdf", fifty_pages), ("dos.pdf", fifty_pages),
            ("exceso.pdf", pdf_sintetico("Marcador sintético.")), ("distinto.txt", fifty_pages),
        ))
        self.assertEqual([d["id"] for d in result["documents"]], ["D3", "D4"])
        self.assertEqual([(i["documentId"], i["message"]) for i in result["issues"]], [
            ("D1", "PDF protegido con contraseña"), ("D2", "PDF dañado o no abrible"),
            ("D5", "El PDF supera el límite de páginas por archivo o por carga"), ("D6", "Formato incompatible con PDF"),
        ])

    async def test_checks_cloud_again_before_each_variable(self):
        await self.mode()

        def finish_first_chat(payload):
            self.ollama.estado_cloud = {"cloud": {"disabled": False}}
            return respuesta_tumor(payload)

        self.ollama.respuesta = finish_first_chat
        _, status, result = await self.complete(await self.upload(
            ("uno.pdf", pdf_sintetico("Tipo de tumor: Sólido.")), fieldIds=[TUMOR, TREATMENT],
        ))
        self.assertEqual(status["state"], "completada_con_incidencias")
        tumor, treatment = result["fields"]
        self.assertEqual((tumor["value"], tumor["clinicalState"]), (1, "respaldado"))
        self.assertEqual(treatment["clinicalState"], "ambiguo_o_insuficiente")
        self.assertIn("nube activada", treatment["reason"])
        self.assertEqual(len(self.ollama.chats), 1)

    async def test_timeout_revokes_pdf_and_prevents_further_sends(self):
        await self.mode()
        entered, release = Event(), Event()

        def wait_for_release(payload):
            entered.set()
            release.wait(5)
            return respuesta_tumor(payload)

        self.ollama.respuesta = wait_for_release
        self.enterContext(patch("src.cu04.web.execution.RUN_TIMEOUT", 0.5))
        response = await self.upload(("uno.pdf", pdf_sintetico("Tipo de tumor: Sólido.")),
                                     fieldIds=[TUMOR, TREATMENT])
        self.assertEqual(response.status_code, 202)
        url = response.headers["location"]
        try:
            for _ in range(100):
                status = (await self.client.get(url, headers=self.owner)).json()
                if status["state"] == "fallida":
                    break
                await asyncio.sleep(.01)
            self.assertTrue(entered.is_set())
            self.assertEqual(status["issue"]["code"], "execution_timeout")
            self.assertEqual((await self.client.get(url + "/documents/D1", headers=self.owner)).status_code, 404)
        finally:
            release.set()
        for _ in range(100):
            if not list((self.root / "runs").glob("run-*")):
                break
            await asyncio.sleep(.01)
        self.assertFalse(list((self.root / "runs").glob("run-*")))
        self.assertEqual(len(self.ollama.chats), 1)

    async def test_cancelling_a_scan_reaps_the_paddle_worker_before_cleaning(self):
        await self.mode()
        marker = self.root / "started"
        worker = self.root / "worker.py"
        worker.write_text(
            "import json, os, sys, time\n"
            'print(json.dumps({"metadata": {}}), flush=True)\n'
            "sys.stdin.readline()\n"
            f"open({str(marker)!r}, 'w').write(str(os.getpid()))\n"
            "time.sleep(8)\n",
            encoding="utf-8",
        )
        models = self.root / "models"
        for name in ("PP-OCRv6_small_det", "PP-OCRv6_small_rec"):
            (models / "official_models" / name).mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {
            "CU04_OCR_PADDLE_PYTHON": sys.executable, "CU04_OCR_MODELS": str(models),
        }))
        self.enterContext(patch("src.ocr_benchmark.paddle_adapter.WORKER", worker))
        filename = "onco_escaneado_consulta.pdf"
        response = await self.upload((filename, (FIXTURES / filename).read_bytes()))
        self.assertEqual(response.status_code, 202)
        for _ in range(150):
            if marker.exists():
                break
            await asyncio.sleep(.01)
        self.assertTrue(marker.exists(), "El subproceso debe recibir el raster de la página")
        url = response.headers["location"]
        self.assertEqual((await self.client.delete(url, headers=self.owner)).status_code, 204)
        self.assertEqual((await self.client.get(url + "/documents/D1", headers=self.owner)).status_code, 404)
        for _ in range(150):
            if not list((self.root / "runs").glob("run-*")):
                break
            await asyncio.sleep(.01)
        self.assertFalse(list((self.root / "runs").glob("run-*")))
        self.assertFalse(self.ollama.chats)
        if os.name == "posix":
            with self.assertRaises(ProcessLookupError):
                os.kill(int(marker.read_text()), 0)

    def tesseract_process(self, program):
        executable = self.root / "tesseract"
        executable.write_text(
            f"#!{sys.executable}\n"
            "import os, sys, time\n"
            "if '--version' in sys.argv:\n"
            "    print('tesseract 5.3.4')\n"
            "elif '--list-langs' in sys.argv:\n"
            "    print('Idiomas sintéticos\\nspa\\nglg\\nfra\\neng')\n"
            "else:\n" + program,
            encoding="utf-8",
        )
        executable.chmod(0o700)
        self.enterContext(patch.dict(os.environ, {"CU04_OCR_TESSERACT_BIN": str(executable)}))
        self.enterContext(patch("src.cu04.doc.OCR_TIMEOUT", 1))
        self.enterContext(patch("src.cu04.doc._OCRLocal._paddle", side_effect=EngineError("Pesos no configurados")))

    @unittest.skipUnless(os.name == "posix", "El ejecutable sintético usa shebang")
    async def test_tesseract_receives_the_full_raster_when_pipe_writes_are_slow(self):
        await self.mode()
        self.ollama.respuesta = respuesta_tumor
        self.tesseract_process(
            "    time.sleep(.25)\n"
            "    if not sys.stdin.buffer.read().endswith(bytes.fromhex('49454e44ae426082')):\n"
            "        sys.exit(1)\n"
            "    print('level\\tleft\\ttop\\twidth\\theight\\tblock_num\\tpar_num\\tline_num\\ttext')\n"
            "    print('5\\t130\\t90\\t350\\t40\\t1\\t1\\t1\\tTipo de tumor: Sólido.')\n"
        )
        filename = "onco_escaneado_consulta.pdf"
        _, _, result = await self.complete(await self.upload((filename, (FIXTURES / filename).read_bytes())))
        self.assertIn("contingencia OCR Tesseract", result["issues"][0]["effect"])
        self.assertEqual(result["fields"][0]["value"], 1)

    @unittest.skipUnless(os.name == "posix", "El ejecutable sintético usa shebang")
    async def test_tesseract_page_timeout_keeps_the_pdf_and_reports_incomplete_reading(self):
        await self.mode()
        marker = self.root / "tesseract-pid"
        self.tesseract_process(
            "    sys.stdin.buffer.read()\n"
            f"    open({str(marker)!r}, 'w').write(str(os.getpid()))\n"
            "    time.sleep(8)\n"
        )
        filename = "onco_escaneado_consulta.pdf"
        pdf = (FIXTURES / filename).read_bytes()
        url, status, result = await self.complete(await self.upload((filename, pdf)))
        self.assertEqual(status["state"], "completada_con_incidencias")
        self.assertEqual(result["issues"][-1]["message"], "Tiempo límite de Tesseract superado")
        self.assertEqual(result["fields"][0]["clinicalState"], "ambiguo_o_insuficiente")
        self.assertFalse(self.ollama.chats)
        self.assertTrue(marker.exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)
        self.assertEqual((await self.client.get(url + "/documents/D1", headers=self.owner)).content, pdf)
        await self.client.delete(url, headers=self.owner)
        self.assertFalse(list((self.root / "runs").glob("run-*")))

    async def test_example_prompts_are_restricted_to_explicit_selection(self):
        await self.mode()
        _, _, result = await self.complete(await self.client.post("/api/executions", headers=self.owner, json={
            "exampleId": "seguimiento", "singlePatient": True, "fieldIds": [TREATMENT],
        }))
        self.assertEqual([f["id"] for f in result["fields"]], [TREATMENT])
        self.assertEqual([json.loads(chat["messages"][1]["content"])["variable"]["id"] for chat in self.ollama.chats],
                         [TREATMENT])
