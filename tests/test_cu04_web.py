"""REV-001-CA01–04, CA09–10 y CA19 mediante la interfaz HTTP del piloto."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pymupdf
from httpx import ASGITransport, AsyncClient

from src.cu04.doc import leer_pdf_digital
from src.cu04.web import create_app


ORIGIN = "http://127.0.0.1:8000"
RUNS = "/api/executions"
FIELDS = ["tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CRASH_SERVER = """
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from httpx import ASGITransport, AsyncClient
from src.cu04.web import create_app

async def main():
    app = create_app(temp_root=Path(sys.argv[1]), settings_root=Path(sys.argv[1]).with_name("preferences"))
    origin = "http://127.0.0.1:8000"
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client:
            headers = {"Origin": origin}
            session = await client.post("/api/session", headers={**headers, "X-CU04-Session": "new"})
            headers["Authorization"] = "Bearer " + session.json()["token"]
            run = await client.post("/api/executions", headers=headers, json={
                "exampleId": "seguimiento", "singlePatient": True, "fieldIds": ["tipo_tumor1"],
            })
            url = run.headers["location"]
            while True:
                result = await client.get(url + "/result", headers=headers)
                if result.status_code == 200:
                    break
                await asyncio.sleep(0.01)
            ready = Path(sys.argv[2])
            ready.with_suffix(".tmp").write_text(json.dumps([headers, url]), encoding="utf-8")
            ready.with_suffix(".tmp").replace(ready)
            await asyncio.Event().wait()

asyncio.run(main())
"""


class WebTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = self.stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "web"
        self.now = 0
        self.app = create_app(temp_root=self.root, settings_root=self.root.with_name("preferences"), clock=lambda: self.now)
        await stack.enter_async_context(self.app.router.lifespan_context(self.app))
        self.client = await stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=self.app), base_url=ORIGIN,
        ))

    async def session(self):
        response = await self.client.post("/api/session", headers={"Origin": ORIGIN, "X-CU04-Session": "new"})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return {"Authorization": f"Bearer {response.json()['token']}", "Origin": ORIGIN}

    async def start(self, headers, **values):
        return await self.client.post(RUNS, headers=headers, json={
            "exampleId": "seguimiento", "singlePatient": True, "fieldIds": FIELDS, **values,
        })

    async def status(self, headers, url):
        response = await self.client.get(url, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def wait(self, headers, url, states):
        for _ in range(500):
            data = await self.status(headers, url)
            if data["state"] in states:
                return data
            await asyncio.sleep(0.01)
        self.fail(f"Estado esperado {states}; último estado {data}")

    async def test_both_pdfs_present_real_results_and_exact_evidence(self):
        headers = await self.session()
        presentation = (await self.client.get("/api/presentation", headers=headers)).json()
        self.assertEqual([item["id"] for item in presentation["examples"]], ["seguimiento", "consulta"])
        self.assertEqual(presentation["fieldIds"], FIELDS)
        catalog = [field for group in presentation["catalog"] for field in group["fields"]]
        self.assertEqual(len(catalog), 75)
        self.assertEqual({field["id"] for field in catalog if field["status"] == "experimental"}, set(FIELDS))
        self.assertFalse(any(field["status"] == "validado" for field in catalog))
        for example, expected_date, quote, state in (
            ("seguimiento", "12/05/2024", "El último seguimiento de la primera línea fue el 12/05/2024.", "completada"),
            ("consulta", None, "Última consulta el 12/05/2024.", "completada_con_incidencias"),
        ):
            with self.subTest(example=example):
                response = await self.start(headers, exampleId=example)
                self.assertEqual(response.status_code, 202, response.text)
                url = response.headers["location"]
                await self.wait(headers, url, {state})
                response = await self.client.get(url + "/result", headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["cache-control"], "no-store")
                body = response.json()
                tumor, treatment, followup = body["fields"]
                self.assertEqual([tumor["value"], treatment["value"], followup["value"]], [1, [2], expected_date])
                self.assertEqual(body["documents"][0]["id"], "D1")
                [evidence] = followup["evidence"]
                x0, y0, x1, y1 = evidence["digitalBox"]
                self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)
                self.assertEqual({key: value for key, value in evidence.items() if key != "digitalBox"}, {
                    "documento_id": "D1", "archivo": f"onco_digital_{example}.pdf",
                    "pagina": 1, "bloque_id": "B3", "fragmento": quote,
                })
                self.assertEqual(followup["clinicalState"], "respaldado" if expected_date else "ambiguo_o_insuficiente")
                self.assertEqual(followup["preparationState"], "validado" if expected_date else "sin_dato")
                self.assertEqual([(o["code"], o["state"]) for o in treatment["options"]],
                                 [("1", "indeterminada"), ("2", "marcada"), ("3", "indeterminada"), ("4", "indeterminada")])
                self.assertEqual(treatment["incorporationState"], "pendiente")
                pdf = body["documents"][0]["pdfUrl"]
                response = await self.client.get(pdf, headers=headers)
                self.assertEqual(response.headers["content-type"], "application/pdf")
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual(response.content, (FIXTURES / f"onco_digital_{example}.pdf").read_bytes())
                self.assertEqual((await self.client.delete(url, headers=headers)).status_code, 204)
                self.assertEqual((await self.client.get(pdf, headers=headers)).status_code, 404)
                self.assertFalse(list(self.root.glob("run-*")))

    async def test_admission_rejects_bad_inputs_and_filters_only_presentation(self):
        headers = await self.session()
        for bad in (
            {"singlePatient": False}, {"singlePatient": 1}, {"exampleId": "contradiccion"},
            {"exampleId": "../tests/fixtures/onco_digital_consulta.pdf"}, {"fieldIds": []},
            {"fieldIds": ["lineas_de_quimioterapia_re"]}, {"fieldIds": [FIELDS[0]] * 2},
            {"pdf": "/ruta/privada.pdf"}, {"config": "/otra/config.json"},
        ):
            with self.subTest(bad=bad):
                response = await self.start(headers, **bad)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("/ruta/privada.pdf", response.text)
        self.assertFalse(list(self.root.glob("run-*")))
        url = (await self.start(headers, fieldIds=[FIELDS[1]])).headers["location"]
        await self.wait(headers, url, {"completada"})
        fields = (await self.client.get(url + "/result", headers=headers)).json()["fields"]
        self.assertEqual([(item["id"], item["value"]) for item in fields], [(FIELDS[1], [2])])

    async def test_a5_devuelve_seguimiento_pendiente_con_ambas_fechas_sinteticas(self):
        prefix = "El último seguimiento de la primera línea fue el "
        fechas = [prefix + "29/02/2000.", prefix + "01/03/2000."]
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            lineas = ["Tipo de tumor: Sólido.", "Recibió quimioterapia.", *fechas]
            for i, linea in enumerate(lineas, 1):
                page.insert_text((50, 50 * i), linea)
            fichero = pdf.tobytes()
        headers = await self.session()
        with patch.dict(self.app.state.runs.fixtures, {"onco_digital_seguimiento.pdf": fichero}):
            url = (await self.start(headers)).headers["location"]
            status = await self.wait(headers, url, {"completada", "completada_con_incidencias", "fallida"})
        self.assertEqual(status["state"], "completada_con_incidencias", status)
        response = await self.client.get(url + "/result", headers=headers)
        self.assertEqual(response.status_code, 200)
        tumor, tratamiento, seguimiento = response.json()["fields"]
        self.assertEqual((tumor["value"], tratamiento["value"]), (1, [2]))
        self.assertEqual((seguimiento["preparationState"], seguimiento["value"]), ("pendiente", None))
        self.assertEqual([e["fragmento"] for e in seguimiento["evidence"]], fechas)
        self.assertIn("revisión", seguimiento["reason"])
        clinical, = seguimiento["clinicalResults"]
        self.assertEqual([m["factDate"] for m in clinical["mentions"]], [
            {"expression": "29/02/2000", "precision": "dia"}, {"expression": "01/03/2000", "precision": "dia"},
        ])
        self.assertEqual([m["evidence"][0]["fragmento"] for m in clinical["mentions"]], fechas)

    async def test_confirma_sugerencia_por_http_sin_modificar_resultado_automatico(self):
        from src.cu04.orquestacion import extraer

        def contextual(*args, **kwargs):
            clinica = extraer(*args, **kwargs)
            [resultado] = clinica.resultados
            resultado.estado = "ambiguo_o_insuficiente"
            resultado.motivo = "Requiere revisión"
            resultado.menciones[0].rol = "contextual"
            return clinica

        owner = await self.session()
        with patch("src.cu04.orquestacion.extraer", contextual):
            url = (await self.start(owner, fieldIds=[FIELDS[2]])).headers["location"]
            await self.wait(owner, url, {"completada_con_incidencias"})
        automatic = (await self.client.get(url + "/result", headers=owner)).json()
        [suggestion] = automatic["fields"][0]["suggestions"]
        command = {"kind": "confirm_suggestion", "fieldId": FIELDS[2], "expectedVersion": 0,
                   "suggestionOrigin": {key: suggestion[key] for key in ("resultId", "mentionId")}}
        before = (await self.client.get(url + "/review", headers=owner)).json()
        self.assertEqual(before["reviewedSet"]["assignments"], [])
        response = await self.client.post(url + "/review/commands", headers=owner, json=command)
        self.assertEqual(response.status_code, 200, response.text)
        [decision] = response.json()["review"]["decisions"]
        self.assertEqual(decision["value"], {"kind": "date_dmy", "value": "12/05/2024"})
        self.assertEqual(decision["suggestionOrigins"], [command["suggestionOrigin"]])
        self.assertEqual((await self.client.get(url + "/result", headers=owner)).json(), automatic)
        self.assertEqual((await self.client.post(url + "/review/commands", headers=owner, json=command)).status_code, 409)

    async def test_review_owns_decisions_and_keeps_v1_result_stable(self):
        owner, other = await self.session(), await self.session()
        url = (await self.start(owner, exampleId="consulta", fieldIds=[FIELDS[2]])).headers["location"]
        await self.wait(owner, url, {"completada_con_incidencias"})
        automatic = (await self.client.get(url + "/result", headers=owner)).json()
        review_url = url + "/review"
        initial = (await self.client.get(review_url, headers=owner)).json()
        self.assertEqual((initial["version"], initial["decisions"]), (0, []))
        self.assertEqual([field["fieldId"] for field in initial["fields"]], [FIELDS[2]])
        self.assertEqual(initial["fields"][0]["visibility"]["state"], "sin_condicion")
        command = {"fieldId": FIELDS[2], "expectedVersion": 0, "kind": "accept"}
        response = await self.client.post(review_url + "/commands", headers=owner, json=command)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        review = response.json()["review"]
        decision, = review["decisions"]
        self.assertEqual((decision["kind"], decision["originalValue"], decision["value"]), ("leave_empty", None, None))
        self.assertNotIn(decision["actor"], owner["Authorization"])
        self.assertRegex(decision["decidedAt"], r"^\d{4}-\d{2}-\d{2}T.*Z$")
        clinical, = automatic["fields"][0]["clinicalResults"]
        self.assertEqual(clinical["state"], "ambiguo_o_insuficiente")
        self.assertEqual(decision["originalOrigins"][0]["resultId"], clinical["resultId"])

        command.update(kind="correct", expectedVersion=1, value={"kind": "date_dmy", "value": "29/2/2000"})
        response = await self.client.post(review_url + "/commands", headers=owner, json=command)
        self.assertEqual(response.status_code, 200, response.text)
        corrected = response.json()["review"]
        self.assertEqual(corrected["version"], 2)
        self.assertEqual(corrected["decisions"][0]["actor"], decision["actor"])
        self.assertEqual(corrected["decisions"][0]["value"]["value"], "29/02/2000")
        self.assertEqual(corrected["reviewedSet"]["assignments"], [])
        self.assertEqual((await self.client.get(url + "/result", headers=owner)).json(), automatic)
        for headers, status in (({}, 401), (other, 404)):
            self.assertEqual((await self.client.get(review_url, headers=headers)).status_code, status)
        self.assertEqual((await self.client.post(review_url + "/commands", headers=other, json=command)).status_code, 404)
        await self.client.delete(url, headers=owner)
        self.assertEqual((await self.client.get(review_url, headers=owner)).status_code, 404)

    async def test_review_command_errors_and_competing_requests_are_atomic(self):
        owner = await self.session()
        url = (await self.start(owner)).headers["location"]
        await self.wait(owner, url, {"completada"})
        review_url = url + "/review"
        commands = review_url + "/commands"
        body = {"fieldId": FIELDS[0], "expectedVersion": 0, "kind": "accept"}
        for url, inputs, status, code in (
            (commands, {"json": {**body, "private_key": "dato sintético excluido"}}, 422, "invalid_review_command"),
            (commands, {"json": {**body, "expectedVersion": True}}, 422, "invalid_review_command"),
            (commands, {"json": {**body, "expectedVersion": 2**53}}, 422, "invalid_review_command"),
            (commands, {"json": {**body, "fieldId": "campo_ajeno"}}, 422, "invalid_review_command"),
            (commands, {"json": {**body, "fieldId": FIELDS[2], "kind": "correct",
                                  "value": {"kind": "date_dmy", "value": "31/02/2000"}}}, 422, "invalid_review_value"),
            (commands + "?x=1", {"json": body}, 422, "invalid_review_command"),
            (commands, {"content": b"{", "headers": {"Content-Type": "application/json"}}, 422, "invalid_review_command"),
            (commands, {"content": b'{"kind":"accept","kind":"reject"}',
                        "headers": {"Content-Type": "application/json"}}, 422, "invalid_review_command"),
            (commands, {"content": b"{}", "headers": {"Content-Type": "application/json", "Content-Length": "65537"}},
             413, "invalid_size"),
            (commands, {"content": b"", "headers": {"Content-Type": "application/json", "Content-Length": "0"}},
             413, "invalid_size"),
            (commands, {"content": b"{}", "headers": {"Content-Type": "application/json", "Transfer-Encoding": "chunked"}},
             413, "invalid_size"),
            (commands, {"content": b"{}", "headers": {"Content-Type": "text/plain"}}, 415, "unsupported_review_media_type"),
            (commands, {"content": b"{}", "headers": {"Content-Type": "application/json", "Content-Length": "3"}},
             413, "invalid_size"),
        ):
            with self.subTest(inputs=inputs):
                headers = {**owner, **inputs.get("headers", {})}
                response = await self.client.post(url, headers=headers, **{k: v for k, v in inputs.items() if k != "headers"})
                self.assertEqual(response.status_code, status, response.text)
                self.assertEqual(response.json()["detail"]["code"], code)
                self.assertNotIn("private_key", response.text)
                self.assertEqual(response.headers["cache-control"], "no-store")

        forged = {**owner, "Origin": "http://127.0.0.1:5173"}
        response = await self.client.post(commands, headers=forged, json=body)
        self.assertEqual((response.status_code, response.json()["detail"]["code"]), (403, "forbidden_origin"))

        results = await asyncio.gather(
            self.client.post(commands, headers=owner, json=body),
            self.client.post(commands, headers=owner, json={**body, "kind": "reject"}),
        )
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        snapshot = (await self.client.get(review_url, headers=owner)).json()
        self.assertEqual((snapshot["version"], len(snapshot["decisions"])), (1, 1))
        conflict = next(result.json() for result in results if result.status_code == 409)
        self.assertEqual(conflict["detail"], {
            "code": "review_version_conflict", "message": "La revisión ha cambiado.", "currentVersion": 1,
        })
        stale = await self.client.post(commands, headers=owner, json={**body, "fieldId": "campo_ajeno"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual((await self.client.get(review_url + "?x=1", headers=owner)).status_code, 422)
        self.assertEqual((await self.client.get(review_url, headers=owner)).json(), snapshot)

    async def test_review_rechecks_lifetime_after_receiving_the_body(self):
        for close in ("delete", "expiry", "session"):
            with self.subTest(close=close):
                owner = await self.session()
                url = (await self.start(owner)).headers["location"]
                await self.wait(owner, url, {"completada"})
                started, release = asyncio.Event(), asyncio.Event()
                encoded = json.dumps({"fieldId": FIELDS[0], "expectedVersion": 0, "kind": "accept"}).encode()

                async def body():
                    started.set()
                    await release.wait()
                    yield encoded

                task = asyncio.create_task(self.client.post(url + "/review/commands", content=body(), headers={
                    **owner, "Content-Type": "application/json", "Content-Length": str(len(encoded)),
                }))
                try:
                    pending, _ = await asyncio.wait(
                        {task, entered := asyncio.create_task(started.wait())},
                        timeout=3, return_when=asyncio.FIRST_COMPLETED,
                    )
                    if entered not in pending:
                        entered.cancel()
                        self.fail("El servidor no inició la recepción del comando")
                    if close == "expiry":
                        self.now += 1800
                    else:
                        target = url if close == "delete" else "/api/session"
                        self.assertEqual((await self.client.delete(target, headers=owner)).status_code, 204)
                finally:
                    release.set()
                    response = await task
                self.assertEqual(response.status_code, 404 if close == "delete" else 401, response.text)
                self.assertFalse(list(self.root.glob("run-*")))

    async def test_csv_ordinary_pilot_stays_blocked(self):
        owner = await self.session()
        url = (await self.start(owner)).headers["location"]
        await self.wait(owner, url, {"completada"})
        status = await self.client.get(url + "/csv", headers=owner)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["reason"], "empty_reviewed_set")
        self.assertFalse(status.json()["available"])

    async def test_research_csv_exports_current_review_without_destination(self):
        owner = await self.session()
        foreign = await self.session()
        url = (await self.start(owner)).headers["location"]
        await self.wait(owner, url, {"completada"})
        csv_url = url + "/research-csv"
        request = {"expectedVersion": 1}

        async def preview(headers=owner, body=request):
            return await self.client.post(csv_url + "/preview", headers=headers, json=body)

        self.assertEqual((await preview(body={"expectedVersion": 0})).status_code, 409)
        self.assertEqual((await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": 0, "fieldId": FIELDS[2], "kind": "accept",
        })).status_code, 200)
        self.assertEqual((await preview(headers={"Origin": ORIGIN})).status_code, 401)
        self.assertEqual((await preview(headers=foreign)).status_code, 404)
        stale = await preview(body={"expectedVersion": 0})
        self.assertEqual(stale.json()["detail"]["code"], "review_version_conflict")

        prepared = await preview()
        self.assertEqual(prepared.status_code, 200, prepared.text)
        self.assertEqual(prepared.headers["cache-control"], "no-store")
        self.assertEqual(prepared.json()["version"], 1)
        self.assertEqual(prepared.json()["csv"],
                         "variable,valor,codigo,estado_revision,estado_clinico,alcance\r\n"
                         "tipo_tumor1,,,pending,respaldado,investigacion\r\n"
                         "tipo_de_tratamiento1,,,pending,respaldado,investigacion\r\n"
                         "fecha_ultimo_seguimiento_l,12/05/2024,,accepted,respaldado,investigacion\r\n")

        async def download(headers=owner):
            return await self.client.post(csv_url + "/download", headers=headers, json={
                "previewId": prepared.json()["previewId"],
            })

        self.assertEqual((await download(foreign)).status_code, 404)
        response = await download()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["content-type"], "text/csv; charset=utf-8")
        self.assertEqual(response.headers["content-disposition"], 'attachment; filename="cu04-investigacion.csv"')
        self.assertEqual(response.content, prepared.json()["csv"].encode("utf-8"))
        self.assertEqual((await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": 1, "fieldId": FIELDS[2], "kind": "undo",
        })).status_code, 200)
        self.assertEqual((await download()).status_code, 409)
        prepared = await preview(body={"expectedVersion": 2})
        self.assertEqual(prepared.status_code, 200)
        self.assertEqual((await self.client.delete(url, headers=owner)).status_code, 204)
        self.assertEqual((await download()).status_code, 404)

    async def test_research_csv_expires_with_session(self):
        owner = await self.session()
        url = (await self.start(owner)).headers["location"]
        await self.wait(owner, url, {"completada"})
        self.assertEqual((await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": 0, "fieldId": FIELDS[2], "kind": "accept",
        })).status_code, 200)
        preview = await self.client.post(url + "/research-csv/preview", headers=owner, json={"expectedVersion": 1})
        self.assertEqual(preview.status_code, 200)
        self.now = 1800
        response = await self.client.post(url + "/research-csv/download", headers=owner,
                                          json={"previewId": preview.json()["previewId"]})
        self.assertEqual(response.status_code, 401)

    async def csv_fixture(self):
        from src.cu04.orquestacion import RecorridoDigital
        from test_cu04_csv_export import export_format
        from test_cu04_revision import sources

        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())) / "csv-web"
        app = create_app(temp_root=root, settings_root=root.with_name("csv-preferences"),
                         clock=lambda: self.now, csv_format=export_format())
        await self.stack.enter_async_context(app.router.lifespan_context(app))
        self.client = await self.stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN,
        ))
        doc, cli, prepared, config, fields = sources()
        package = RecorridoDigital({}, doc, cli, prepared, fields, config, config,
                                   tuple(field.campo_id for field in prepared.campos))
        owner = await self.session()
        with patch("src.cu04.web.execution.ejecutar", return_value=package):
            url = (await self.start(owner)).headers["location"]
            await self.wait(owner, url, {"completada_con_incidencias"})
        return owner, url

    async def test_csv_requires_review_and_confirmed_preview_matches_exact_bytes(self):
        owner, url = await self.csv_fixture()
        foreign = await self.session()
        csv_url = url + "/csv"
        context = {"record": "F001", "event": "basal"}
        request = {"expectedVersion": 0, "operation": "actualizacion", "context": context,
                   "identityConfirmed": True}
        blocked = await self.client.post(csv_url + "/preview", headers=owner, json=request)
        self.assertEqual((blocked.status_code, blocked.json()["detail"]["code"]), (409, "empty_reviewed_set"))
        review = await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": 0, "fieldId": "usos_material", "kind": "accept",
        })
        self.assertEqual(review.status_code, 200)
        stale = await self.client.post(csv_url + "/preview", headers=owner, json=request)
        self.assertEqual(stale.json()["detail"]["code"], "review_version_conflict")
        request["expectedVersion"] = 1
        config = (await self.client.get(csv_url, headers=owner)).json()
        self.assertEqual(config["contextFields"], [{"key": "record", "column": "id_ficticio"},
                                                   {"key": "event", "column": "visita"}])
        self.assertTrue(config["available"])
        for invalid in ({"context": {"record": "F001"}}, {"identityConfirmed": False}, {"assignments": []},
                        {"destination": "otro"}, {"authorized": True}):
            response = await self.client.post(csv_url + "/preview", headers=owner, json=request | invalid)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("F001", response.text)
        self.assertEqual((await self.client.get(csv_url, headers=foreign)).status_code, 404)
        self.assertEqual((await self.client.post(csv_url + "/preview", headers=foreign, json=request)).status_code, 404)
        first = await self.client.post(csv_url + "/preview", headers=owner, json=request)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.headers["cache-control"], "no-store")
        self.assertEqual(first.json()["destination"], "proyecto-ficticio")
        second = await self.client.post(csv_url + "/preview", headers=owner,
                                        json=request | {"context": context | {"record": "F002"}})
        self.assertEqual(second.status_code, 200, second.text)
        first_token = {"previewId": first.json()["previewId"]}
        second_token = {"previewId": second.json()["previewId"]}
        forbidden = await self.client.post(csv_url + "/download", headers=foreign, json=second_token)
        self.assertEqual(forbidden.status_code, 404)
        outdated = await self.client.post(csv_url + "/download", headers=owner, json=first_token)
        self.assertEqual((outdated.status_code, outdated.json()["detail"]["code"]), (409, "csv_preview_conflict"))
        downloaded = await self.client.post(csv_url + "/download", headers=owner, json=second_token)
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.headers["cache-control"], "no-store")
        self.assertEqual(downloaded.headers["x-cu04-csv-status"], "pendiente_importacion_manual")
        self.assertEqual(downloaded.headers["content-disposition"], 'attachment; filename="cu04-sintetico.csv"')
        self.assertEqual(downloaded.content, second.json()["csv"].encode("utf-8"))
        self.assertEqual(downloaded.content, b"id_ficticio,visita,uso_2,uso_6\r\nF002,basal,1,0\r\n")
        changed = await self.client.post(url + "/review/commands", headers=owner, json={
            "expectedVersion": 1, "fieldId": "material_presente", "kind": "correct",
            "value": {"kind": "code", "value": "0"},
        })
        self.assertEqual(changed.status_code, 200)
        outdated = await self.client.post(csv_url + "/download", headers=owner, json=second_token)
        self.assertEqual((outdated.status_code, outdated.json()["detail"]["code"]), (409, "csv_preview_conflict"))

    async def test_prepared_csv_is_revoked_on_close_or_expiry(self):
        for expire in (False, True):
            with self.subTest(expire=expire):
                owner, url = await self.csv_fixture()
                self.assertEqual((await self.client.post(url + "/review/commands", headers=owner, json={
                    "expectedVersion": 0, "fieldId": "usos_material", "kind": "accept",
                })).status_code, 200)
                preview = await self.client.post(url + "/csv/preview", headers=owner, json={
                    "expectedVersion": 1, "operation": "actualizacion", "identityConfirmed": True,
                    "context": {"record": "F001", "event": "basal"},
                })
                self.assertEqual(preview.status_code, 200, preview.text)
                if expire:
                    self.now = 1800
                else:
                    self.assertEqual((await self.client.delete(url, headers=owner)).status_code, 204)
                download = await self.client.post(url + "/csv/download", headers=owner,
                                                  json={"previewId": preview.json()["previewId"]})
                self.assertEqual(download.status_code, 401 if expire else 404)

    async def test_rcp2_http_fixture_keeps_clinical_alternatives_and_revalidates(self):
        from src.cu04 import rcp
        from src.cu04.contracts import clinico, documental
        from src.cu04.orquestacion import RecorridoDigital

        directory = FIXTURES.parents[1] / "docs" / "fixtures"
        data = json.loads((directory / "revision-rcp2-sources.json").read_text())
        exchange = json.loads((directory / "revision-http-examples.json").read_text())["exchange"]
        config = data["configuracion"]
        doc = documental.desde_datos(data["documental"])
        cli = clinico.desde_datos(data["clinica"], doc)
        prepared, fields = rcp.preparar(doc, cli, config)
        package = RecorridoDigital({}, doc, cli, prepared, fields, config, config,
                                   tuple(field.campo_id for field in prepared.campos))
        owner = await self.session()
        with patch("src.cu04.web.execution.ejecutar", return_value=package):
            url = (await self.start(owner)).headers["location"]
            await self.wait(owner, url, {"completada_con_incidencias"})
        automatic = (await self.client.get(url + "/result", headers=owner)).json()
        expected = exchange[0]["response"]
        for actual, example in zip(automatic["fields"], expected["fields"], strict=True):
            for key in ("id", "row", "value", "editor", "options", "clinicalResults", "preparationState",
                        "clinicalState", "incorporationState", "evidence"):
                self.assertEqual(actual[key], example[key], (actual["id"], key))

        for item in exchange[1:8]:
            suffix = "/review"
            if item["method"] == "POST":
                response = await self.client.post(url + suffix + "/commands", headers=owner, json=item["request"])
            else:
                response = await self.client.get(url + suffix, headers=owner)
            self.assertEqual(response.status_code, item["status"], response.text)
            actual = response.json()
            expected = item["response"]
            if response.status_code != 200:
                self.assertEqual(actual, expected)
                continue
            if item["method"] == "POST":
                self.assertEqual(actual["changed"], expected["changed"])
                self.assertEqual(actual["invalidatedFieldIds"], expected["invalidatedFieldIds"])
                actual, expected = actual["review"], expected["review"]
            self.assertEqual(actual["version"], expected["version"])
            actual_set, expected_set = actual["reviewedSet"], expected["reviewedSet"]
            self.assertEqual(actual_set["assignments"], expected_set["assignments"])
            self.assertEqual(actual_set["reviewVersion"], actual["version"])
            self.assertEqual(actual_set["executionId"], url.rsplit("/", 1)[1])
        self.assertEqual((await self.client.get(url + "/result", headers=owner)).json(), automatic)

        await self.client.delete(url, headers=owner)
        alternative = data["clinica"]["resultados"][2]
        alternative.update(estado="contradictorio", seleccion_temporal_pendiente=False,
                           motivo="Dos menciones sintéticas discrepan.")
        alternative["relaciones"][0]["tipo"] = "contradiccion"
        cli = clinico.desde_datos(data["clinica"], doc)
        prepared, fields = rcp.preparar(doc, cli, config)
        package = RecorridoDigital({}, doc, cli, prepared, fields, config, config,
                                   tuple(field.campo_id for field in prepared.campos))
        with patch("src.cu04.web.execution.ejecutar", return_value=package):
            url = (await self.start(owner)).headers["location"]
            await self.wait(owner, url, {"completada_con_incidencias"})
        field = (await self.client.get(url + "/result", headers=owner)).json()["fields"][2]
        self.assertIsNone(field["value"])
        self.assertEqual(field["clinicalState"], "contradictorio")
        clinical, = field["clinicalResults"]
        self.assertEqual([mention["mentionId"] for mention in clinical["mentions"]], ["M1", "M2"])
        self.assertEqual(clinical["relations"], [
            {"firstMentionId": "M1", "secondMentionId": "M2", "kind": "contradiccion"},
        ])

    async def test_review_only_publishes_for_a_live_execution(self):
        from src.cu04.web.execution import ejecutar

        entered, release = Event(), Event()

        def finish_after_close(*args, **kwargs):
            package = ejecutar(*args, **kwargs)
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test timeout")
            return package

        owner = await self.session()
        with patch("src.cu04.web.execution.ejecutar", finish_after_close):
            try:
                url = (await self.start(owner)).headers["location"]
                async with asyncio.timeout(3):
                    while not entered.is_set():
                        await asyncio.sleep(0.01)
                response = await self.client.get(url + "/review", headers=owner)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"]["code"], "review_unavailable")
                job = self.app.state.runs.job
                self.assertEqual((await self.client.delete(url, headers=owner)).status_code, 204)
            finally:
                release.set()
            await asyncio.wait_for(job, 3)
        self.assertEqual((await self.client.get(url + "/review", headers=owner)).status_code, 404)
        self.assertEqual((await self.client.get(url + "/result", headers=owner)).status_code, 404)
        self.assertFalse(list(self.root.glob("run-*")))

    async def test_host_origin_session_and_execution_isolation(self):
        for headers in (
            {"Host": "example.invalid", "Origin": ORIGIN, "X-CU04-Session": "new"},
            {"Origin": "http://127.0.0.1:9000", "X-CU04-Session": "new"},
            {"Origin": "null", "X-CU04-Session": "new"},
            {"Origin": ORIGIN}, {"X-CU04-Session": "new"},
        ):
            self.assertEqual((await self.client.post("/api/session", headers=headers)).status_code, 403)
        for origin in ("null", "https://otro-origin.invalid", "http://127.0.0.1:5173"):
            headers = {"Origin": origin, "Access-Control-Request-Method": "POST",
                       "Access-Control-Request-Headers": "x-cu04-session"}
            response = await self.client.options("/api/session", headers=headers)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("access-control-allow-origin", response.headers)
            self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        async with AsyncClient(transport=ASGITransport(app=self.app, client=("192.0.2.1", 9999)),
                               base_url=ORIGIN) as remote:
            self.assertEqual((await remote.get("/api/openapi.json")).status_code, 403)
        owner, other = await self.session(), await self.session()
        url = (await self.start(owner)).headers["location"]
        for suffix in ("", "/result", "/documents/D1", "/documents/D2"):
            self.assertEqual((await self.client.get(url + suffix)).status_code, 401)
            self.assertEqual((await self.client.get(url + suffix, headers=other)).status_code, 404)
        self.assertEqual((await self.client.delete(url, headers=other)).status_code, 404)
        self.assertEqual((await self.client.delete(url, headers={"Authorization": owner["Authorization"]})).status_code, 403)
        forged = {**owner, "Origin": "http://127.0.0.1:5173"}
        self.assertEqual((await self.client.delete(url, headers=forged)).status_code, 403)
        self.assertEqual((await self.client.options(url, headers=forged)).status_code, 403)
        await self.wait(owner, url, {"completada"})
        self.assertEqual((await self.client.get(url + "/documents/D1", headers=other)).status_code, 404)
        self.assertEqual((await self.client.get(url + "/documents/D2", headers=owner)).status_code, 404)

    async def test_close_while_running_revokes_access_and_keeps_worker_bounded(self):
        from src.cu04.orquestacion import extraer

        entered, release = Event(), Event()

        def slow(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test timeout")
            return extraer(*args, **kwargs)

        with patch("src.cu04.orquestacion.extraer", slow):
            try:
                owner, other = await self.session(), await self.session()
                url = (await self.start(owner)).headers["location"]
                for _ in range(200):
                    if entered.is_set():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set())
                status = await self.status(owner, url)
                self.assertEqual((status["state"], status["stage"]), ("en_curso", "clinica"))
                self.assertEqual((await self.client.get(url + "/result", headers=owner)).status_code, 409)
                self.assertEqual((await self.start(owner)).status_code, 409)
                self.assertEqual((await self.start(other)).status_code, 409)
                self.assertEqual((await self.client.delete(url, headers=owner)).status_code, 204)
                self.assertEqual((await self.client.get(url, headers=owner)).status_code, 404)
                self.assertEqual((await self.start(other)).status_code, 409)
            finally:
                release.set()
            for _ in range(500):
                if not list(self.root.glob("run-*")):
                    break
                await asyncio.sleep(0.01)
            self.assertFalse(list(self.root.glob("run-*")))
            self.assertEqual((await self.start(other)).status_code, 202)

    async def test_pipeline_failure_is_sanitized_and_does_not_invent_result(self):
        with patch("src.cu04.web.execution.ejecutar", side_effect=RuntimeError("/ruta/privada.pdf")):
            headers = await self.session()
            url = (await self.start(headers)).headers["location"]
            state = await self.wait(headers, url, {"fallida"})
            self.assertEqual(state["issue"]["code"], "pipeline_failed")
            self.assertNotIn("privada", str(state))
            self.assertEqual((await self.client.get(url + "/result", headers=headers)).status_code, 409)

    async def test_stage_failures_report_the_stage_and_keep_results_unavailable(self):
        headers = await self.session()
        for frontera, etapa, codigo in (
            ("extraer", "clinica", "fallo_clinico"),
            ("preparar", "preparacion", "fallo_preparacion"),
        ):
            with self.subTest(etapa=etapa), patch(
                f"src.cu04.orquestacion.{frontera}", side_effect=RuntimeError("/ruta/privada.pdf"),
            ):
                url = (await self.start(headers)).headers["location"]
                state = await self.wait(headers, url, {"fallida"})
                self.assertEqual(state["stage"], etapa)
                self.assertEqual(state["issue"]["code"], codigo)
                self.assertEqual(state["issue"]["stage"], etapa)
                if etapa == "clinica":
                    self.assertEqual(state["issue"]["diagnosticCode"], "ejecucion_clinica_fallida")
                    self.assertRegex(state["issue"]["diagnosticId"], r"^[0-9a-f]{32}$")
                self.assertNotIn("privada", str(state))
                self.assertEqual((await self.client.get(url + "/result", headers=headers)).status_code, 409)
                await self.client.delete(url, headers=headers)

    async def test_no_usable_text_returns_insufficient_results(self):
        with tempfile.TemporaryDirectory() as temporal, pymupdf.open() as pdf:
            path = Path(temporal) / "vacio.pdf"
            pdf.new_page()
            pdf.save(path)
            entrada = leer_pdf_digital(path, single_patient=True)
        with patch("src.cu04.orquestacion.leer_pdf_digital", return_value=entrada):
            headers = await self.session()
            url = (await self.start(headers)).headers["location"]
            state = await self.wait(headers, url, {"completada_con_incidencias"})
            self.assertEqual(state["stage"], "preparacion")
            response = await self.client.get(url + "/result", headers=headers)
            self.assertEqual(response.status_code, 200)
            for field in response.json()["fields"]:
                self.assertEqual(field["clinicalState"], "ambiguo_o_insuficiente")
                self.assertIsNone(field["value"])
                self.assertIn("contenido utilizable", field["reason"])

    async def test_expiry_erases_private_run_without_polling(self):
        headers = await self.session()
        url = (await self.start(headers)).headers["location"]
        await self.wait(headers, url, {"completada"})
        [directory] = self.root.glob("run-*")
        pdf = directory / "onco_digital_seguimiento.pdf"
        if os.name == "nt":
            for path in (self.root, directory, pdf):
                self.assert_private_dacl(path)
        else:
            self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(pdf.stat().st_mode & 0o777, 0o600)
        self.now = 31 * 60
        for _ in range(200):
            if not directory.exists():
                break
            await asyncio.sleep(0.01)
        self.assertFalse(directory.exists())
        self.assertEqual((await self.client.get(url, headers=headers)).status_code, 401)
        self.assertEqual((await self.client.get(url, headers=await self.session())).status_code, 404)

    async def test_session_close_cleans_temporaries(self):
        headers = await self.session()
        url = (await self.start(headers)).headers["location"]
        await self.wait(headers, url, {"completada"})
        self.assertEqual((await self.client.delete("/api/session", headers=headers)).status_code, 204)
        self.assertFalse(list(self.root.glob("run-*")))
        self.assertEqual((await self.client.get(url, headers=headers)).status_code, 401)

    def assert_private_dacl(self, path):
        import ntsecuritycon
        import win32api
        import win32con
        import win32security

        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
        finally:
            token.Close()
        descriptor = win32security.GetNamedSecurityInfo(
            str(path), win32security.SE_FILE_OBJECT,
            win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
        )
        self.assertEqual(descriptor.GetSecurityDescriptorOwner(), sid)
        dacl = descriptor.GetSecurityDescriptorDacl()
        self.assertEqual(dacl.GetAceCount(), 1)
        header, mask, trustee = dacl.GetAce(0)
        expected = (win32security.ACCESS_ALLOWED_ACE_TYPE, ntsecuritycon.FILE_ALL_ACCESS, sid)
        self.assertEqual((header[0], mask, trustee), expected)
        if path == self.root:
            self.assertTrue(descriptor.GetSecurityDescriptorControl()[0] & win32security.SE_DACL_PROTECTED)
        else:
            self.assertTrue(header[1] & win32security.INHERITED_ACE)

    async def test_process_crash_releases_lock_and_next_server_discards_old_session(self):
        root = self.root.parent / "crash"
        ready = self.root.parent / "ready.json"
        with subprocess.Popen(
            [sys.executable, "-c", CRASH_SERVER, str(root), str(ready)],
            cwd=FIXTURES.parents[1], stderr=subprocess.PIPE, text=True,
        ) as child:
            try:
                for _ in range(500):
                    if ready.exists() or child.poll() is not None:
                        break
                    await asyncio.sleep(0.02)
                if not ready.exists():
                    stderr = child.stderr.read() if child.poll() is not None else ""
                    self.fail(f"El servidor hijo no produjo un resultado: {stderr}")
                headers, url = json.loads(ready.read_text(encoding="utf-8"))
                other = create_app(temp_root=root)
                with self.assertRaisesRegex(RuntimeError, "Ya hay un servidor"):
                    async with other.router.lifespan_context(other):
                        self.fail("El segundo proceso no puede usar el directorio activo")
                self.assertEqual(len(list(root.glob("run-*"))), 1)
            finally:
                child.kill()
                child.wait(timeout=10)

        restarted = create_app(temp_root=root)
        async with restarted.router.lifespan_context(restarted):
            self.assertFalse(list(root.glob("run-*")))
            async with AsyncClient(transport=ASGITransport(app=restarted), base_url=ORIGIN) as client:
                self.assertEqual((await client.get("/api/presentation", headers=headers)).status_code, 401)
                session = await client.post("/api/session", headers={"Origin": ORIGIN, "X-CU04-Session": "new"})
                self.assertEqual(session.status_code, 201)
                fresh = {"Authorization": f"Bearer {session.json()['token']}"}
                self.assertEqual((await client.get(url, headers=fresh)).status_code, 404)

    async def test_startup_rejects_an_existing_root_open_to_other_users(self):
        unsafe = self.root.parent / "unsafe"
        if os.name == "nt":
            import win32file
            import win32security

            attributes = win32security.SECURITY_ATTRIBUTES()
            attributes.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
                "D:P(A;OICI;FA;;;WD)", 1,
            )
            win32file.CreateDirectory(str(unsafe), attributes)
        else:
            unsafe.mkdir()
            unsafe.chmod(0o755)
        remainder = unsafe / "run-stale"
        remainder.mkdir()
        app = create_app(temp_root=unsafe)
        with self.assertRaisesRegex(RuntimeError, "DACL protegida|permisos 0700"):
            async with app.router.lifespan_context(app):
                self.fail("El servidor debe rechazar permisos amplios antes de limpiar")
        self.assertTrue(remainder.is_dir())

    async def test_startup_rejects_a_root_pointing_to_another_directory(self):
        target = self.root.parent / "target"
        app = create_app(temp_root=target)
        async with app.router.lifespan_context(app):
            pass
        leftover = target / "run-stale"
        leftover.mkdir()
        alias = self.root.parent / "alias"
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(alias), str(target)],
                           check=True, capture_output=True)
            self.addCleanup(alias.rmdir)
        else:
            alias.symlink_to(target, target_is_directory=True)
        aliased_app = create_app(temp_root=alias)
        with self.assertRaisesRegex(RuntimeError, "sin enlaces"):
            async with aliased_app.router.lifespan_context(aliased_app):
                self.fail("No debe usarse ni limpiarse una raíz enlazada")
        self.assertTrue(leftover.is_dir())

    async def test_openapi_and_proxy_origin(self):
        headers = {"Host": "127.0.0.1:5173", "Origin": "http://127.0.0.1:5173", "X-CU04-Session": "new"}
        self.assertEqual((await self.client.post("/api/session", headers=headers)).status_code, 201)
        schema = (await self.client.get("/api/openapi.json")).json()
        create = schema["paths"][RUNS]["post"]
        self.assertIn("requestBody", create)
        self.assertEqual(create["security"], [{"HTTPBearer": []}])
        self.assertIn("application/pdf", schema["paths"][RUNS + "/{run_id}/documents/{document_id}"]
                      ["get"]["responses"]["200"]["content"])
        self.assertNotIn("SalidaClinica", schema["components"]["schemas"])

    async def test_rejects_replaced_fixture_at_startup(self):
        fake = self.root.parent / "fixtures"
        fake.mkdir()
        (fake / "onco_digital_seguimiento.pdf").write_bytes((FIXTURES / "onco_digital_consulta.pdf").read_bytes())
        replaced = create_app(temp_root=self.root.parent / "other")
        with patch("src.cu04.web.execution.FIXTURES", fake):
            with self.assertRaisesRegex(RuntimeError, "versión sintética"):
                async with replaced.router.lifespan_context(replaced):
                    self.fail("Una fixture sustituida debe impedir el arranque")

    async def test_second_server_cannot_delete_active_temporaries(self):
        headers = await self.session()
        url = (await self.start(headers)).headers["location"]
        await self.wait(headers, url, {"completada"})
        other = create_app(temp_root=self.root)
        with self.assertRaisesRegex(RuntimeError, "Ya hay un servidor"):
            async with other.router.lifespan_context(other):
                self.fail("El segundo servidor no debe abrir el directorio activo")
        self.assertEqual((await self.client.get(url + "/documents/D1", headers=headers)).status_code, 200)
