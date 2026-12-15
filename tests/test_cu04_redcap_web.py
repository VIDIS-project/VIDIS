"""Contrato HTTP de actualización controlada REDCap."""

import asyncio
import json
import tempfile
import unittest
from threading import Event
from unittest.mock import patch

import redcap_synthetic_server as synthetic
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from src.cu04.web import create_app
from tests.test_cu04_ollama import OllamaDoble
from tests.test_cu04_upload import CONSULTATION_TEXT, FIXTURES, TUMOR, respuesta_tumor, scanned_engine

ORIGIN = "http://127.0.0.1:8000"


class RedcapWebTests(unittest.IsolatedAsyncioTestCase):
    async def open_pilot(self, **kwargs):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.now = 0
        app = create_app(temp_root=root / "runs", settings_root=root / "settings",
                         clock=lambda: self.now, **kwargs)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        self.addAsyncCleanup(lifespan.__aexit__, None, None, None)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN)
        self.addAsyncCleanup(self.client.aclose)

    async def session(self):
        session = await self.client.post("/api/session", headers={"Origin": ORIGIN, "X-CU04-Session": "new"})
        return {"Origin": ORIGIN, "Authorization": "Bearer " + session.json()["token"]}

    async def start(self, owner):
        response = await self.client.post("/api/executions", headers=owner, json={
            "exampleId": "seguimiento", "singlePatient": True, "fieldIds": ["tipo_tumor1"],
        })
        url = response.headers["location"]
        for _ in range(500):
            if (await self.client.get(url + "/result", headers=owner)).status_code == 200:
                return url
            await asyncio.sleep(.01)
        self.fail("La ejecución sintética no terminó")

    async def test_pilot_v1_is_blocked_and_only_owner_can_query(self):
        await self.open_pilot()
        owner = await self.session()
        url = await self.start(owner)
        response = await self.client.get(url + "/redcap", headers=owner)
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["available"], response.json()["reason"]), (False, "redcap_not_configured"))
        self.assertEqual((await self.client.get(url + "/redcap", headers=await self.session())).status_code, 404)

    async def fixture(self, *, auto=False):
        self.transport = synthetic.RedcapTransport()
        self.transport.creation_auto = auto
        await self.open_pilot(redcap_config=synthetic.config(self.transport, enable_creation=True), csv_format=synthetic.csv_format())
        owner = await self.session()
        with patch("src.cu04.web.execution.ejecutar", return_value=synthetic.package()):
            url = await self.start(owner)
        return owner, url

    async def review(self, owner, url, version, field="usos_material", kind="accept"):
        response = await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": version, "fieldId": field, "kind": kind,
        })
        self.assertEqual(response.status_code, 200, response.text)

    async def prepare(self, owner, url, record="SYN-001", version=1, **overrides):
        return await self.client.post(url + "/redcap/preview", headers=owner, json={
            "expectedVersion": version, "context": {"record": record, "event": synthetic.EVENT},
            "identityConfirmed": True, **overrides,
        })

    async def confirm(self, owner, url, operation, conflicts=()):
        return await self.client.post(f'{url}/redcap/operations/{operation["id"]}/confirm', headers=owner, json={
            "version": operation["version"], "conflicts": list(conflicts),
        })

    async def test_reviewed_ocr_upload_stays_out_of_synthetic_incorporation(self):
        transport = synthetic.RedcapTransport()
        ollama = OllamaDoble()
        ollama.respuesta = respuesta_tumor
        await self.open_pilot(ollama_transport=ollama, ollama_asistida=False, csv_format=synthetic.csv_format(),
                              redcap_config=synthetic.config(transport, enable_creation=True))
        owner = await self.session()
        prefs_path = "/api/settings/preferences"
        prefs = (await self.client.get(prefs_path, headers=owner)).json()
        prefs["inference"].update(mode="local", localModel="clinico:8b")
        self.assertEqual((await self.client.put(prefs_path, headers=owner, json=prefs)).status_code, 204)

        filename = "onco_escaneado_consulta.pdf"
        original = (FIXTURES / filename).read_bytes()
        with patch("src.cu04.doc._OCRLocal._paddle", return_value=scanned_engine(CONSULTATION_TEXT)):
            response = await self.client.post("/api/executions/uploads", headers=owner,
                data={"selection": json.dumps({"singlePatient": True, "fieldIds": [TUMOR]})},
                files={"files": (filename, original, "application/pdf")})
            self.assertEqual(response.status_code, 202, response.text)
            url = response.headers["location"]
            for _ in range(500):
                result = await self.client.get(url + "/result", headers=owner)
                if result.status_code == 200:
                    break
                await asyncio.sleep(.01)
        self.assertEqual(result.status_code, 200, result.text)
        [field] = result.json()["fields"]
        [quote] = field["evidence"]
        self.assertEqual((field["value"], quote["readingSource"], quote["pagina"]), (1, "ocr", 1))
        self.assertEqual(quote["ocrBox"], [.1, .1, .7, .13])
        await self.review(owner, url, 0, field=TUMOR)

        context = {"record": "SYN-001", "event": synthetic.EVENT}
        for path, code in (("redcap", "redcap_incompatible_review"), ("csv", "empty_reviewed_set")):
            status = (await self.client.get(f"{url}/{path}", headers=owner)).json()
            self.assertEqual((status["available"], status["version"], status["reason"]), (False, 1, code))
            for operation in ("actualizacion", "alta"):
                preview = await self.client.post(f"{url}/{path}/preview", headers=owner, json={
                    "expectedVersion": 1, "context": context, "identityConfirmed": True, "operation": operation,
                })
                self.assertEqual((preview.status_code, preview.json()["detail"]["code"]), (409, code))
        self.assertFalse(transport.writes)

        pdf_url = result.json()["documents"][0]["pdfUrl"]
        self.assertEqual((await self.client.get(pdf_url, headers=owner)).content, original)
        self.assertEqual((await self.client.delete(url, headers=owner)).status_code, 204)
        for path in (pdf_url, url + "/review", url + "/redcap", url + "/csv"):
            self.assertEqual((await self.client.get(path, headers=owner)).status_code, 404)

    async def test_confirmacion_exporta_solo_la_opcion_revisada_por_csv_y_redcap(self):
        await self.comprobar_exportacion_sugerencia(respaldo_verificado=True)

    async def test_pista_sin_respaldo_solo_se_incorpora_tras_confirmacion(self):
        await self.comprobar_exportacion_sugerencia(respaldo_verificado=False)

    async def comprobar_exportacion_sugerencia(self, *, respaldo_verificado):
        from src.cu04.orquestacion import RecorridoDigital
        from test_cu04_revision import sources_with

        def contextual(_, cli):
            campo = next(r for r in cli["resultados"] if r["variable_id"] == "usos_material")
            mencion = campo["menciones"][0]
            campo.update(estado="ambiguo_o_insuficiente", motivo="Requiere revisión")
            if respaldo_verificado:
                campo["menciones"] = [{**mencion, "rol": "contextual"}]
            else:
                campo.update(menciones=[], pistas_revision=[{
                    "id": mencion["id"], "valor": mencion["valor"], "sujeto": mencion["sujeto"],
                    "polaridad": mencion["polaridad"],
                    "bloques": [mencion["evidencias"][0]["referencia"]],
                }])
                campo["cobertura"]["desenlace_busqueda"] = "interrumpida"

        doc, clinica, preparado, config, campos = sources_with(contextual)
        paquete = RecorridoDigital({}, doc, clinica, preparado, campos, config, config,
                                   tuple(c.campo_id for c in preparado.campos))
        with patch.object(synthetic, "package", return_value=paquete):
            owner, url = await self.fixture()
        for destino in ("csv", "redcap"):
            estado = (await self.client.get(f"{url}/{destino}", headers=owner)).json()
            self.assertFalse(estado["available"])
        origen = {"resultId": "C_usos_material", "mentionId": "M1"}
        comando = {"expectedVersion": 0, "fieldId": "usos_material"}
        if respaldo_verificado:
            comando.update(kind="confirm_suggestion", suggestionOrigin=origen)
        else:
            comando.update(kind="correct", suggestionOrigins=[origen], value={
                "kind": "checkbox", "options": {"2": "si", "6": "no", "8": "sin_determinar"},
            })
        respuesta = await self.client.post(url + "/review/commands", headers=owner, json=comando)
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        [assignment] = respuesta.json()["review"]["reviewedSet"]["assignments"]
        self.assertEqual(assignment["options"][0]["origins"], [origen])
        if not respaldo_verificado:
            self.assertEqual(assignment["options"][1], {"optionCode": "6", "value": 0, "origins": []})
        csv = (await self.client.post(url + "/csv/preview", headers=owner, json={
            "expectedVersion": 1, "operation": "actualizacion", "identityConfirmed": True,
            "context": {"record": "SYN-001", "event": synthetic.EVENT},
        })).json()
        download = await self.client.post(url + "/csv/download", headers=owner, json={"previewId": csv["previewId"]})
        esperado = (b"demo_id,visita,uso_2\r\nSYN-001,basal_arm_1,1\r\n" if respaldo_verificado
                    else b"demo_id,visita,uso_2,uso_6\r\nSYN-001,basal_arm_1,1,0\r\n")
        self.assertEqual(download.content, esperado)
        preview = (await self.prepare(owner, url)).json()
        self.assertEqual(preview["state"], "pendiente_confirmacion", preview)
        self.assertEqual(self.transport.writes, [])
        self.assertEqual((await self.confirm(owner, url, preview)).status_code, 200)
        valores = {"usos_material___2": "1"}
        if not respaldo_verificado:
            valores["usos_material___6"] = "0"
        self.assertEqual(self.transport.writes, [("SYN-001", valores)])

    async def test_editar_casillas_conserva_origen_automatico_de_la_opcion_intacta(self):
        owner, url = await self.fixture()
        response = await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": 0, "fieldId": "usos_material", "kind": "correct",
            "value": {"kind": "checkbox", "options": {"2": "si", "6": "sin_determinar", "8": "si"}},
        })
        self.assertEqual(response.status_code, 200, response.text)
        [assignment] = response.json()["review"]["reviewedSet"]["assignments"]
        opciones = {option["optionCode"]: option for option in assignment["options"]}
        self.assertTrue(opciones["2"]["origins"])
        self.assertEqual(opciones["8"]["origins"], [])
        self.assertNotIn("6", opciones)

    async def test_updates_once_and_csv_stays_independent(self):
        owner, url = await self.fixture()
        self.assertEqual((await self.prepare(owner, url, version=0)).json()["detail"]["code"], "empty_reviewed_set")
        await self.review(owner, url, 0)
        self.assertTrue((await self.client.get(url + "/redcap", headers=owner)).json()["available"])
        invalid = await self.prepare(owner, url, authorized=True)
        self.assertEqual(invalid.json()["detail"]["code"], "invalid_redcap_command")
        preview = (await self.prepare(owner, url)).json()
        self.assertEqual(preview["state"], "pendiente_confirmacion")
        self.assertEqual(preview["context"], {"record": "SYN-001", "event": synthetic.EVENT})
        self.assertEqual([(entry["previous"], entry["proposed"]) for entry in preview["diff"]],
                         [(None, "1"), (None, "0")])
        self.assertIn({"fieldId": "usos_material", "optionCode": "8", "reason": "indeterminada"}, preview["exclusions"])
        unauthorized = await self.confirm(await self.session(), url, preview)
        self.assertEqual(unauthorized.status_code, 404)
        csv = (await self.client.post(url + "/csv/preview", headers=owner, json={
            "expectedVersion": 1, "operation": "actualizacion", "identityConfirmed": True,
            "context": {"record": "SYN-001", "event": synthetic.EVENT},
        })).json()
        confirmations = await asyncio.gather(*(self.confirm(owner, url, preview) for _ in range(2)))
        self.assertTrue(all(result.status_code == 200 for result in confirmations))
        result = await self.client.get(f'{url}/redcap/operations/{preview["id"]}', headers=owner)
        self.assertEqual(result.json()["state"], "verificada")
        self.assertEqual(self.transport.writes, [("SYN-001", dict(zip(synthetic.COLS, ("1", "0"))))])
        download = await self.client.post(url + "/csv/download", headers=owner, json={"previewId": csv["previewId"]})
        self.assertEqual(download.content, b"demo_id,visita,uso_2,uso_6\r\nSYN-001,basal_arm_1,1,0\r\n")
        self.assertEqual((await self.prepare(owner, url, "SYN-002")).json()["state"], "sin_cambios")

    async def test_conflicts_revision_identity_and_remote_changes(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        blocked = (await self.prepare(owner, url, "SYN-003")).json()
        self.assertEqual((blocked["state"], blocked["code"]), ("bloqueada", "overwrite_blocked"))
        self.assertEqual(blocked["diff"][0]["kind"], "conflicto")
        allowed = (await self.prepare(owner, url, "SYN-004")).json()
        self.assertEqual((await self.confirm(owner, url, allowed)).status_code, 409)
        self.assertEqual((await self.confirm(owner, url, allowed, (synthetic.COLS[0],))).json()["state"], "verificada")
        remote = (await self.prepare(owner, url, "SYN-006")).json()
        self.assertEqual((await self.confirm(owner, url, remote)).json()["code"], "diff_changed")
        replaced = (await self.prepare(owner, url)).json()
        invalid = (await self.prepare(owner, url, identityConfirmed=False)).json()
        self.assertEqual(invalid["state"], "bloqueada")
        self.assertEqual((await self.confirm(owner, url, replaced)).json()["code"], "source_changed")
        preview = (await self.prepare(owner, url)).json()
        await self.review(owner, url, 1, "material_presente")
        self.assertEqual((await self.confirm(owner, url, preview)).json()["code"], "source_changed")
        self.assertEqual((await self.prepare(owner, url)).json()["detail"]["code"], "review_version_conflict")
        self.assertEqual(len(self.transport.writes), 1)

    async def test_timeout_remains_protected_after_review_change_and_reconciles(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        preview = (await self.prepare(owner, url, "SYN-005")).json()
        uncertain = (await self.confirm(owner, url, preview)).json()
        self.assertEqual(uncertain["state"], "resultado_incierto")
        self.assertNotIn("detalle-remoto-sintetico", str(uncertain))
        await self.review(owner, url, 1, "material_presente")
        retry = (await self.prepare(owner, url, "SYN-005", version=2)).json()
        self.assertEqual(retry["code"], "unresolved_update")
        status = (await self.client.get(url + "/redcap", headers=owner)).json()
        self.assertEqual([item["id"] for item in status["operations"]], [preview["id"]])
        resolved = await self.client.post(f'{url}/redcap/operations/{preview["id"]}/reconcile', headers=owner)
        self.assertEqual(resolved.json()["state"], "verificada")
        self.assertEqual(len(self.transport.writes), 1)

    async def prepare_creation(self, owner, url, *, record="NEW-001", identity="PERSON-A", version=1):
        context = {"identity": identity, "event": synthetic.EVENT}
        if record is not None:
            context["record"] = record
        return await self.client.post(url + "/redcap/preview", headers=owner, json={
            "expectedVersion": version, "context": context, "identityConfirmed": True, "operation": "alta",
        })

    async def test_creation_has_exact_preview_and_one_dispatch(self):
        owner, url = await self.fixture()
        unavailable = await self.prepare_creation(owner, url, version=0)
        self.assertEqual(unavailable.json()["detail"]["code"], "empty_reviewed_set")
        await self.review(owner, url, 0)
        status = (await self.client.get(url + "/redcap", headers=owner)).json()
        self.assertEqual(status["creation"]["idStrategy"], "explicit")
        response = await self.prepare_creation(owner, url)
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertEqual((preview["operation"], preview["state"], preview["reviewVersion"]),
                         ("alta", "pendiente_confirmacion", 1))
        self.assertEqual(preview["payload"], {
            "demo_id": "NEW-001", "redcap_event_name": synthetic.EVENT, "demo_identity": "PERSON-A",
            "usos_material___2": "1", "usos_material___6": "0",
        })
        self.assertEqual((await self.confirm(await self.session(), url, preview)).status_code, 404)
        self.assertEqual((await self.confirm(owner, url, preview, ("demo_identity",))).status_code, 409)
        results = await asyncio.gather(*(self.confirm(owner, url, preview) for _ in range(2)))
        self.assertTrue(all(result.status_code == 200 for result in results))
        result = await self.client.get(f'{url}/redcap/operations/{preview["id"]}', headers=owner)
        self.assertEqual((result.json()["state"], result.json()["recordId"]), ("verificada", "NEW-001"))
        self.assertEqual(self.transport.create_requests, 1)
        self.assertEqual(self.transport.writes, [])
        duplicate = await self.prepare_creation(owner, url, record="NEW-002")
        self.assertEqual(duplicate.json()["code"], "duplicate_identity")

    async def test_autonumber_and_lost_identifier_reconcile_to_definitive_id(self):
        owner, url = await self.fixture(auto=True)
        await self.review(owner, url, 0)
        status = (await self.client.get(url + "/redcap", headers=owner)).json()
        self.assertEqual(status["creation"]["idStrategy"], "auto")
        invalid = (await self.prepare_creation(owner, url)).json()
        self.assertEqual(invalid["code"], "identity_unverified")
        preview = (await self.prepare_creation(owner, url, record=None)).json()
        self.assertNotIn("demo_id", preview["payload"])
        self.transport.creation_failure = "unknown_id"
        result = (await self.confirm(owner, url, preview)).json()
        self.assertEqual((result["state"], result["recordId"]), ("resultado_incierto", None))
        result = await self.client.post(f'{url}/redcap/operations/{preview["id"]}/reconcile', headers=owner)
        self.assertEqual((result.json()["state"], result.json()["recordId"]), ("verificada", "1"))
        self.assertEqual(self.transport.create_requests, 1)

    async def test_timeout_prevents_second_creation_after_closing_session(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        preview = (await self.prepare_creation(owner, url)).json()
        self.assertEqual(preview.get("state"), "pendiente_confirmacion")
        self.transport.creation_failure = "timeout_before"
        result = await self.confirm(owner, url, preview)
        self.assertEqual(result.json()["state"], "resultado_incierto")
        await self.review(owner, url, 1, "material_presente")
        self.assertEqual((await self.prepare_creation(owner, url, version=2)).json()["code"], "unresolved_creation")
        self.assertEqual((await self.client.delete("/api/session", headers=owner)).status_code, 204)
        owner = await self.session()
        with patch("src.cu04.web.execution.ejecutar", return_value=synthetic.package()):
            new_url = await self.start(owner)
        await self.review(owner, new_url, 0)
        self.assertEqual((await self.confirm(owner, new_url, preview)).status_code, 404)
        blocked = await self.prepare_creation(owner, new_url, record="NEW-002")
        self.assertEqual(blocked.json()["code"], "creation_lookup_inconclusive")
        self.assertEqual(self.transport.create_requests, 1)

    async def test_creation_permission_revoked_after_preview_blocks_dispatch(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        preview = (await self.prepare_creation(owner, url)).json()
        self.assertEqual(preview["state"], "pendiente_confirmacion")
        self.transport.allowed = False
        result = await self.confirm(owner, url, preview)
        self.assertEqual(result.json()["state"], "bloqueada")
        self.assertEqual(result.json()["code"], "source_changed")
        blocked = await self.prepare_creation(owner, url)
        self.assertEqual(blocked.json()["state"], "no_autorizada")
        self.assertEqual(self.transport.create_requests, 0)

    async def test_creation_confirmation_expires_after_review_or_mode_changes(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        preview = (await self.prepare_creation(owner, url)).json()
        self.assertEqual(preview.get("state"), "pendiente_confirmacion")
        await self.prepare(owner, url)
        self.assertEqual((await self.confirm(owner, url, preview)).json()["code"], "source_changed")
        preview = (await self.prepare_creation(owner, url)).json()
        await self.review(owner, url, 1, "material_presente")
        self.assertEqual((await self.confirm(owner, url, preview)).json()["code"], "source_changed")
        self.assertEqual(self.transport.create_requests, 0)
        self.assertEqual(self.transport.writes, [])

    async def wait_for_event(self, event):
        for _ in range(200):
            if event.is_set():
                return
            await asyncio.sleep(.01)
        self.fail("La operación no llegó al transporte")

    async def test_withdrawal_and_deadline_during_reread_prevent_admission(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        for cause in ("permission", "deadline"):
            with self.subTest(cause=cause):
                operation = (await self.prepare(owner, url)).json()
                entered, released = Event(), Event()

                def block():
                    entered.set()
                    if not released.wait(5):
                        raise AssertionError("La relectura no se desbloqueó")

                self.transport.before_read = block
                task = asyncio.create_task(self.confirm(owner, url, operation))
                try:
                    await self.wait_for_event(entered)
                    if cause == "permission":
                        self.transport.allowed = False
                    else:
                        self.now = 1800
                finally:
                    released.set()
                response = await task
                if cause == "permission":
                    self.assertEqual(response.json()["state"], "no_autorizada")
                    self.transport.allowed = True
                else:
                    self.assertEqual(response.status_code, 401)
                self.transport.before_read = None
                self.assertEqual(self.transport.writes, [])

    async def test_execution_revocation_before_and_after_admission(self):
        owner, before = await self.fixture()
        for admitted in (False, True):
            with self.subTest(admitted=admitted):
                if admitted:
                    with patch("src.cu04.web.execution.ejecutar", return_value=synthetic.package()):
                        url = await self.start(owner)
                else:
                    url = before
                await self.review(owner, url, 0)
                operation = (await self.prepare(owner, url)).json()
                entered, released = Event(), Event()

                def block():
                    entered.set()
                    if not released.wait(5):
                        raise AssertionError("El transporte no se desbloqueó")

                if admitted:
                    self.transport.after_write = block
                else:
                    self.transport.before_read = block
                task = asyncio.create_task(self.confirm(owner, url, operation))
                try:
                    await self.wait_for_event(entered)
                    self.assertEqual((await self.client.delete(url, headers=owner)).status_code, 204)
                finally:
                    released.set()
                self.assertEqual((await task).status_code, 404)
                self.assertEqual(len(self.transport.writes), int(admitted))
                self.transport.before_read = None

    async def test_injected_config_still_requires_rcp2(self):
        transport = synthetic.RedcapTransport()
        await self.open_pilot(redcap_config=synthetic.config(transport))
        owner = await self.session()
        url = await self.start(owner)
        status = (await self.client.get(url + "/redcap", headers=owner)).json()
        self.assertEqual((status["available"], status["reason"]), (False, "redcap_incompatible_review"))
        self.assertEqual(transport.read_count, {})

    async def test_publish_review_during_preflight_invalidates_operation(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        operation = (await self.prepare(owner, url)).json()
        entered, released = Event(), Event()

        def block():
            entered.set()
            if not released.wait(5):
                raise AssertionError("La relectura no se desbloqueó")

        self.transport.before_read = block
        task = asyncio.create_task(self.confirm(owner, url, operation))
        try:
            await self.wait_for_event(entered)
            in_progress = await self.client.get(f'{url}/redcap/operations/{operation["id"]}', headers=owner)
            self.assertTrue(in_progress.json()["checking"])
            await self.review(owner, url, 1, "material_presente")
        finally:
            released.set()
        result = await task
        self.assertEqual((result.json()["state"], result.json()["code"]), ("bloqueada", "source_changed"))
        self.assertEqual(self.transport.writes, [])

    async def test_deadline_is_checked_after_the_last_permission_check(self):
        owner, url = await self.fixture()
        await self.review(owner, url, 0)
        operation = (await self.prepare(owner, url)).json()

        def move_clock_on_final_check():
            if self.transport.read_count["SYN-001"] == 2:
                self.now = 1800

        self.transport.before_authorize = move_clock_on_final_check
        self.assertEqual((await self.confirm(owner, url, operation)).status_code, 401)
        self.assertEqual(self.transport.writes, [])
