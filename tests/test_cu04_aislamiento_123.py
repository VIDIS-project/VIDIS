"""Garantías HTTP T06 y T07 de aislamiento, concurrencia, cancelación, reinicio y privacidad (#123)."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

import redcap_synthetic_server as synthetic
from src.cu04.web import create_app
from src.cu04.web.execution import SESSION_TTL
from tests.coleccion_sintetica import DATE, FIELD, FILENAME, NOTE, PDF_TEXT, pdf_fixture, responder as responder_coleccion
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_texto import QUOTE, respuesta_sintetica
from tests.test_cu04_upload import pdf_sintetico

ROOT = Path(__file__).resolve().parents[1]

CRASH_COLLECTION_SERVER = """
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from httpx import ASGITransport, AsyncClient
from src.cu04.web import create_app
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.coleccion_sintetica import FIELD, FILENAME, NOTE, pdf_fixture
from tests.test_cu04_ollama import HOST, OllamaDoble

async def main():
    temp_root = Path(sys.argv[1])
    settings_root = temp_root.with_name("preferences")
    ready = Path(sys.argv[2])
    doble = OllamaDoble()
    doble.respuesta = lambda payload: {
        "done": True, "done_reason": "stop",
        "message": {"content": json.dumps({"propuestas": [{"valor": "12/05/2024", "bloques": ["1", "2"]}]})},
    }
    PreferenceFile(settings_root).save(Preferences(
        inference=InferencePreferences(mode="local", localModel=doble.modelos[0]),
        redcap=RedcapPreferences(),
    ))
    app = create_app(
        temp_root=temp_root, settings_root=settings_root,
        ollama_transport=doble, ollama_asistida=True, collection_demo=True,
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=HOST) as client:
            headers = {"Origin": HOST}
            session = await client.post("/api/session", headers={**headers, "X-CU04-Session": "new"})
            headers["Authorization"] = "Bearer " + session.json()["token"]
            selection = {"schemaVersion": "1.2", "singlePatient": True, "fieldIds": [FIELD]}
            run = await client.post("/api/executions/sources", headers=headers, files=[
                ("selection", (None, json.dumps(selection))),
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                ("text", (None, json.dumps(NOTE))),
                ("text", (None, json.dumps("Segunda nota sintética CANARIO-CRASH-T2"))),
            ])
            assert run.status_code == 202, run.text
            url = run.headers["location"]
            while True:
                result = await client.get(url + "/result", headers=headers)
                if result.status_code == 200:
                    break
                await asyncio.sleep(0.01)
            payload = [headers, url, [source["url"] for source in result.json()["sources"]]]
            ready.with_suffix(".tmp").write_text(json.dumps(payload), encoding="utf-8")
            ready.with_suffix(".tmp").replace(ready)
            await asyncio.Event().wait()

asyncio.run(main())
"""


def build_multipart(parts: list[tuple[str, bytes, str | None, str | None]], boundary: bytes = b"cu04-boundary") -> tuple[str, bytes]:
    chunks = []
    for name, payload, filename, content_type in parts:
        disposition = f'form-data; name="{name}"'
        if filename is not None:
            disposition += f'; filename="{filename}"'
        header = f"--{boundary.decode()}\r\nContent-Disposition: {disposition}\r\n"
        if content_type is not None:
            header += f"Content-Type: {content_type}\r\n"
        chunks.append(header.encode("utf-8") + b"\r\n" + payload + b"\r\n")
    chunks.append(b"--" + boundary + b"--\r\n")
    return f"multipart/form-data; boundary={boundary.decode()}", b"".join(chunks)


async def send_paused_asgi(app, *, path: str, headers: dict[str, str], content_type: str, body: bytes,
                           first_chunk_delivered: asyncio.Event, proceed: asyncio.Event,
                           outcome: str = "complete"):
    """Envía una petición POST por ASGI pausándola tras el primer fragmento del cuerpo."""
    split = max(1, len(body) // 3)
    raw_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", HOST.encode("ascii")),
        (b"content-type", content_type.encode("ascii")),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    for key, value in headers.items():
        if key.lower() not in {"host", "origin", "content-type", "content-length"}:
            raw_headers.append((key.lower().encode("ascii"), value.encode("ascii")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": raw_headers,
        "client": ("127.0.0.1", 54321),
        "server": ("127.0.0.1", 8000),
    }

    step = 0

    async def receive():
        nonlocal step
        if step == 0:
            step = 1
            return {"type": "http.request", "body": body[:split], "more_body": True}
        if step == 1:
            step = 2
            first_chunk_delivered.set()
            await proceed.wait()
            if outcome == "disconnect":
                return {"type": "http.disconnect"}
            return {"type": "http.request", "body": body[split:], "more_body": False}
        await asyncio.sleep(0)
        return {"type": "http.disconnect"}

    status = None
    response_body = bytearray()

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            response_body.extend(message.get("body", b""))

    await app(scope, receive, send)
    return status, bytes(response_body)


class AislamientoHttpT06T07Test(unittest.IsolatedAsyncioTestCase):
    async def setup_app(self, *, ollama_asistida: bool = True, collection_demo: bool = True,
                        with_destinations: bool = False):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cu04-123-")))
        now = [100.0]
        doble = OllamaDoble()
        redcap_calls = []
        redcap_config = None
        csv_format = None
        if with_destinations:
            class TrackedRedcapTransport(synthetic.RedcapTransport):
                def __call__(self, destination, form):
                    redcap_calls.append(("call", destination, dict(form)))
                    return super().__call__(destination, form)

                def authorize(self, actor, context):
                    redcap_calls.append(("authorize", actor, context))
                    return super().authorize(actor, context)

            redcap_config = synthetic.config(TrackedRedcapTransport(), enable_creation=True)
            redcap_calls.clear()
            csv_format = synthetic.csv_format()

        app = create_app(
            temp_root=root / "runs",
            settings_root=root / "prefs",
            clock=lambda: now[0],
            ollama_transport=doble,
            ollama_asistida=ollama_asistida,
            collection_demo=collection_demo,
            csv_format=csv_format,
            redcap_config=redcap_config,
        )
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = await stack.enter_async_context(AsyncClient(transport=ASGITransport(app=app), base_url=HOST))
        owner = await self.open_session(client)
        prefs = (await client.get("/api/settings/preferences", headers=owner)).json()
        prefs["inference"].update(mode="local", localModel=doble.modelos[0])
        self.assertEqual((await client.put("/api/settings/preferences", headers=owner, json=prefs)).status_code, 204)
        return app, client, owner, doble, now, root, redcap_calls

    async def open_session(self, client: AsyncClient) -> dict[str, str]:
        response = await client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        self.assertEqual(response.status_code, 201, response.text)
        return {"Origin": HOST, "Authorization": "Bearer " + response.json()["token"]}

    async def wait_done(self, client: AsyncClient, headers: dict[str, str], url: str):
        for _ in range(300):
            state = (await client.get(url, headers=headers)).json()
            if state["state"] not in ("recibida", "en_curso"):
                break
            await asyncio.sleep(0.01)
        self.assertIn(state["state"], ("completada", "completada_con_incidencias"), state)
        result = await client.get(url + "/result", headers=headers)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    async def start_collection(self, client: AsyncClient, headers: dict[str, str], *, pdf_bytes: bytes,
                               notes: list[str], filename: str = FILENAME):
        selection = {"schemaVersion": "1.2", "singlePatient": True, "fieldIds": [FIELD]}
        files = [
            ("selection", (None, json.dumps(selection))),
            ("files", (filename, pdf_bytes, "application/pdf")),
            *[("text", (None, json.dumps(note))) for note in notes],
        ]
        return await client.post("/api/executions/sources", headers=headers, files=files)

    async def start_text(self, client: AsyncClient, headers: dict[str, str], text: str):
        return await client.post("/api/executions/text", headers=headers, json={
            "schemaVersion": "1.1", "text": text, "singlePatient": True, "fieldIds": [FIELD],
        })

    async def start_pdf(self, client: AsyncClient, headers: dict[str, str], pdf_bytes: bytes,
                        filename: str = FILENAME):
        return await client.post(
            "/api/executions/uploads", headers=headers,
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": [FIELD]})},
            files=[("files", (filename, pdf_bytes, "application/pdf"))],
        )

    async def test_t06_titularidad_y_caducidad_revocan_juntos_todos_los_recursos_de_coleccion(self):
        _, client, owner, doble, now, root, _ = await self.setup_app(ollama_asistida=True, collection_demo=True)
        doble.respuesta = lambda payload: {
            "done": True, "done_reason": "stop",
            "message": {"content": json.dumps({"propuestas": [{"valor": "12/05/2024", "bloques": ["1", "2"]}]})},
        }
        started = await self.start_collection(
            client, owner, pdf_bytes=pdf_fixture(),
            notes=["Nota T1 CANARIO-REV-T1", "Nota T2 CANARIO-REV-T2"],
        )
        self.assertEqual(started.status_code, 202, started.text)
        url = started.headers["location"]
        result = await self.wait_done(client, owner, url)
        self.assertEqual([s["id"] for s in result["sources"]], ["D1", "T1", "T2"])
        self.assertEqual(len(list((root / "runs").glob("run-*"))), 1)

        foreign = await self.open_session(client)
        invalid = {"Origin": HOST, "Authorization": "Bearer token-invalido-sintetico"}
        command = {"fieldId": FIELD, "expectedVersion": 0, "kind": "leave_empty"}
        get_routes = (url, url + "/result", url + "/review",
                      url + "/documents/D1", url + "/text-blocks/T1", url + "/text-blocks/T2")

        # Sesión ajena válida -> 404; token inválido -> 401.
        for route in get_routes:
            self.assertEqual((await client.get(route, headers=owner)).status_code, 200, route)
            self.assertEqual((await client.get(route, headers=foreign)).status_code, 404, route)
            self.assertEqual((await client.get(route, headers=invalid)).status_code, 401, route)
        self.assertEqual((await client.post(url + "/review/commands", headers=foreign, json=command)).status_code, 404)
        self.assertEqual((await client.post(url + "/review/commands", headers=invalid, json=command)).status_code, 401)

        # En t + TTL - 1 todavía vive; al llegar exactamente a t + TTL expira (401 para titular, 404 para sesión válida).
        now[0] += SESSION_TTL - 1
        self.assertEqual((await client.get(url + "/text-blocks/T2", headers=owner)).status_code, 200)
        now[0] += 1
        fresh = await self.open_session(client)
        for route in get_routes:
            self.assertEqual((await client.get(route, headers=owner)).status_code, 401, route)
            self.assertEqual((await client.get(route, headers=fresh)).status_code, 404, route)
        self.assertEqual((await client.post(url + "/review/commands", headers=owner, json=command)).status_code, 401)
        self.assertEqual((await client.post(url + "/review/commands", headers=fresh, json=command)).status_code, 404)
        self.assertFalse(list((root / "runs").glob("run-*")))

    async def test_t06_reapertura_reutilizando_identificadores_con_misma_y_nueva_sesion(self):
        # 1) Texto estricto A -> cerrar -> Texto estricto B (misma sesión y sesión nueva) -> PDF B.
        _, client, owner, doble, _, root, _ = await self.setup_app(ollama_asistida=False, collection_demo=False)
        quote_a = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024"
        quote_b = "Último seguimiento de la primera línea de FOLFOX el 20/02/2025"
        text_a = "😀 CANARIO-A\n" + quote_a
        text_b = "😀 CANARIO-B\n" + quote_b
        quote_pdf_b = "Último seguimiento de la primera línea de FOLFOX el 03/03/2026"

        def respond_strict(payload):
            text = json.loads(payload["messages"][1]["content"])["bloques"][0]["texto"]
            if "CANARIO-A" in text:
                return respuesta_sintetica(payload, quote=quote_a)
            if "CANARIO-B" in text:
                data = respuesta_sintetica(payload, quote=quote_b)
                body = json.loads(data["message"]["content"])
                body["menciones"][0]["valor"] = "20/02/2025"
                body["menciones"][0]["fecha_hecho"]["expresion"] = "20/02/2025"
                data["message"]["content"] = json.dumps(body)
                return data
            # PDF B
            data = json.loads(payload["messages"][1]["content"])
            ref = data["bloques"][0]["referencia"]
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
                "variable_id": FIELD, "desenlace_busqueda": "terminada", "bloques_evaluados": [ref],
                "menciones": [{
                    "id": "M1", "rol": "candidato", "polaridad": "afirmada", "sujeto": "paciente",
                    "valor": "03/03/2026", "fecha_hecho": {"expresion": "03/03/2026", "precision": "dia"},
                    "evidencias": [{"referencia": ref, "fragmento": quote_pdf_b,
                                    "aporta": ["mencion", "fecha_hecho"]}],
                }],
            })}}

        doble.respuesta = respond_strict
        for same_session in (True, False):
            with self.subTest(same_session=same_session):
                owner_a = await self.open_session(client)
                run_a = (await self.start_text(client, owner_a, text_a)).headers["location"]
                res_a = await self.wait_done(client, owner_a, run_a)
                self.assertEqual(res_a["fields"][0]["value"], "12/05/2024")
                self.assertEqual((await client.post(run_a + "/review/commands", headers=owner_a, json={
                    "fieldId": FIELD, "expectedVersion": 0, "kind": "accept",
                })).status_code, 200)
                self.assertEqual((await client.delete(run_a, headers=owner_a)).status_code, 204)

                owner_b = owner_a if same_session else await self.open_session(client)
                run_b = (await self.start_text(client, owner_b, text_b)).headers["location"]
                self.assertNotEqual(run_a, run_b)
                res_b = await self.wait_done(client, owner_b, run_b)
                self.assertEqual(res_b["fields"][0]["value"], "20/02/2025")
                self.assertNotIn("CANARIO-A", json.dumps(res_b))
                orig_b = (await client.get(res_b["textBlocks"][0]["textUrl"], headers=owner_b)).json()
                self.assertEqual(orig_b["text"], text_b)
                rev_b = (await client.get(run_b + "/review", headers=owner_b)).json()
                self.assertEqual((rev_b["version"], rev_b["decisions"]), (0, []))
                # La ejecución A sigue revocada incluso si B usa el mismo token vigente.
                for old_route in (run_a, run_a + "/result", run_a + "/review", run_a + "/text-blocks/T1"):
                    self.assertEqual((await client.get(old_route, headers=owner_b)).status_code, 404)
                self.assertEqual((await client.delete(run_b, headers=owner_b)).status_code, 204)

                # Texto -> PDF en la misma sesión o nueva sesión.
                pdf_b = pdf_sintetico(f"CANARIO-PDF-B. {quote_pdf_b}.")
                run_pdf = (await self.start_pdf(client, owner_b, pdf_b, filename="mismo.pdf")).headers["location"]
                res_pdf = await self.wait_done(client, owner_b, run_pdf)
                self.assertEqual(res_pdf["fields"][0]["value"], "03/03/2026")
                self.assertNotIn("CANARIO-B", json.dumps(res_pdf))
                self.assertEqual((await client.get(res_pdf["documents"][0]["pdfUrl"], headers=owner_b)).content, pdf_b)
                self.assertEqual((await client.get(run_pdf + "/text-blocks/T1", headers=owner_b)).status_code, 404)
                rev_pdf = (await client.get(run_pdf + "/review", headers=owner_b)).json()
                self.assertEqual((rev_pdf["version"], rev_pdf["decisions"]), (0, []))
                self.assertEqual((await client.delete(run_pdf, headers=owner_b)).status_code, 204)
                self.assertFalse(list((root / "runs").glob("run-*")))

        # 2) Colección A -> confirmar sugerencia -> cerrar -> Colección B reutilizando D1, T1, nombre PDF y variable.
        _, col_client, col_owner, col_doble, _, col_root, _ = await self.setup_app(
            ollama_asistida=True, collection_demo=True,
        )

        def respond_col_ab(payload):
            content = payload["messages"][1]["content"]
            val = "11/01/2024" if "CANARIO-COL-A" in content else "22/02/2025"
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
                "propuestas": [{"valor": val, "bloques": ["1", "2"]}],
            })}}

        col_doble.respuesta = respond_col_ab
        pdf_a = pdf_sintetico("Informe A CANARIO-COL-A")
        pdf_b = pdf_sintetico("Informe B CANARIO-COL-B")
        note_a = "Nota A CANARIO-COL-A"
        note_b = "Nota B CANARIO-COL-B"

        run_a = (await self.start_collection(col_client, col_owner, pdf_bytes=pdf_a, notes=[note_a], filename="mismo.pdf")).headers["location"]
        res_a = await self.wait_done(col_client, col_owner, run_a)
        sugg_a, = res_a["fields"][0]["suggestions"]
        self.assertEqual(sugg_a["displayValue"], "11/01/2024")
        self.assertEqual((await col_client.post(run_a + "/review/commands", headers=col_owner, json={
            "fieldId": FIELD, "expectedVersion": 0, "kind": "confirm_suggestion",
            "suggestionOrigin": {"resultId": sugg_a["resultId"], "mentionId": sugg_a["mentionId"]},
        })).status_code, 200)
        self.assertEqual((await col_client.delete(run_a, headers=col_owner)).status_code, 204)

        run_b = (await self.start_collection(col_client, col_owner, pdf_bytes=pdf_b, notes=[note_b], filename="mismo.pdf")).headers["location"]
        self.assertNotEqual(run_a, run_b)
        res_b = await self.wait_done(col_client, col_owner, run_b)
        self.assertEqual([s["id"] for s in res_b["sources"]], ["D1", "T1"])
        self.assertEqual(res_b["fields"][0]["suggestions"][0]["displayValue"], "22/02/2025")
        self.assertNotIn("CANARIO-COL-A", json.dumps(res_b))
        self.assertEqual((await col_client.get(res_b["sources"][0]["url"], headers=col_owner)).content, pdf_b)
        self.assertEqual((await col_client.get(res_b["sources"][1]["url"], headers=col_owner)).json()["text"], note_b)
        rev_b = (await col_client.get(run_b + "/review", headers=col_owner)).json()
        self.assertEqual((rev_b["version"], rev_b["decisions"]), (0, []))
        for old_route in (run_a + "/documents/D1", run_a + "/text-blocks/T1", run_a + "/result", run_a + "/review"):
            self.assertEqual((await col_client.get(old_route, headers=col_owner)).status_code, 404)
        self.assertEqual((await col_client.delete(run_b, headers=col_owner)).status_code, 204)
        self.assertFalse(list((col_root / "runs").glob("run-*")))

    async def test_t06_reserva_concurrente_a_medio_recibir_desconexion_cancelacion_y_caducidad(self):
        app, client, owner, doble, now, _, _ = await self.setup_app(ollama_asistida=True, collection_demo=True)
        doble.respuesta = responder_coleccion
        competitor = await self.open_session(client)

        text_body = json.dumps({
            "schemaVersion": "1.1", "text": NOTE, "singlePatient": True, "fieldIds": [FIELD],
        }).encode("utf-8")
        pdf_ct, pdf_body = build_multipart([
            ("selection", json.dumps({"singlePatient": True, "fieldIds": [FIELD]}).encode("utf-8"), None, None),
            ("files", pdf_fixture(), FILENAME, "application/pdf"),
        ])
        col_ct, col_body = build_multipart([
            ("selection", json.dumps({"schemaVersion": "1.2", "singlePatient": True, "fieldIds": [FIELD]}).encode("utf-8"), None, None),
            ("files", pdf_fixture(), FILENAME, "application/pdf"),
            ("text", json.dumps(NOTE).encode("utf-8"), None, None),
        ])

        # (primera ruta a medio recibir, competidor concurrente, modo de interrupción)
        scenarios = [
            ("text_vs_pdf_disconnect", "/api/executions/text", "application/json", text_body, "pdf", "disconnect"),
            ("pdf_vs_text_cancel", "/api/executions/uploads", pdf_ct, pdf_body, "text", "cancel"),
            ("col_vs_text_disconnect", "/api/executions/sources", col_ct, col_body, "text", "disconnect"),
            ("col_vs_pdf_cancel", "/api/executions/sources", col_ct, col_body, "pdf", "cancel"),
        ]

        for label, path, ct, body, rival_kind, interruption in scenarios:
            with self.subTest(scenario=label):
                doble.chats.clear()
                delivered = asyncio.Event()
                proceed = asyncio.Event()
                task = asyncio.create_task(send_paused_asgi(
                    app, path=path, headers=owner, content_type=ct, body=body,
                    first_chunk_delivered=delivered, proceed=proceed, outcome=interruption,
                ))
                await asyncio.wait_for(delivered.wait(), timeout=3)

                # Mientras la primera recepción está a mitad, la reserva compartida rechaza al competidor con 409.
                if rival_kind == "pdf":
                    rival = await self.start_pdf(client, competitor, pdf_fixture())
                else:
                    rival = await self.start_text(client, competitor, NOTE)
                self.assertEqual(rival.status_code, 409, rival.text)
                self.assertEqual(rival.json()["detail"]["code"], "execution_busy")

                if interruption == "cancel":
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    proceed.set()
                    status, _ = await asyncio.wait_for(task, timeout=3)
                    self.assertIn(status, (413, 422))

                # El motor no procesó la entrada incompleta y la reserva quedó libre para la siguiente solicitud.
                self.assertEqual(doble.chats, [])
                next_run = await self.start_collection(client, competitor, pdf_bytes=pdf_fixture(), notes=[NOTE])
                self.assertEqual(next_run.status_code, 202, next_run.text)
                url = next_run.headers["location"]
                await self.wait_done(client, competitor, url)
                self.assertEqual((await client.delete(url, headers=competitor)).status_code, 204)

        # Caducidad y cierre explícito de sesión durante la recepción a medio cuerpo.
        for reason in ("close_session", "expire_ttl"):
            with self.subTest(session_interruption=reason):
                doble.chats.clear()
                sess = await self.open_session(client)
                delivered = asyncio.Event()
                proceed = asyncio.Event()
                task = asyncio.create_task(send_paused_asgi(
                    app, path="/api/executions/sources", headers=sess, content_type=col_ct, body=col_body,
                    first_chunk_delivered=delivered, proceed=proceed, outcome="complete",
                ))
                await asyncio.wait_for(delivered.wait(), timeout=3)
                if reason == "close_session":
                    self.assertEqual((await client.delete("/api/session", headers=sess)).status_code, 204)
                else:
                    now[0] += SESSION_TTL + 1
                proceed.set()
                status, _ = await asyncio.wait_for(task, timeout=3)
                self.assertEqual(status, 401)
                self.assertEqual(doble.chats, [])
                # Tras liberarse la reserva, una sesión nueva entra con 202.
                fresh = await self.open_session(client)
                next_run = await self.start_collection(client, fresh, pdf_bytes=pdf_fixture(), notes=[NOTE])
                self.assertEqual(next_run.status_code, 202, next_run.text)
                url = next_run.headers["location"]
                await self.wait_done(client, fresh, url)
                self.assertEqual((await client.delete(url, headers=fresh)).status_code, 204)

    async def test_t06_motor_tardio_con_canarios_y_temporales_separando_revocacion_de_drenaje(self):
        _, client, owner, doble, _, root, _ = await self.setup_app(ollama_asistida=True, collection_demo=True)
        entered = Event()
        release = Event()

        def slow_a(payload):
            entered.set()
            if not release.wait(5):
                raise AssertionError("No se liberó el motor tardío")
            # Canario distinto en la respuesta tardía de A: no debe publicarse jamás.
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
                "propuestas": [{"valor": "09/09/2029", "bloques": ["1", "2"]}],
            })}}

        doble.respuesta = slow_a
        try:
            started_a = await self.start_collection(
                client, owner, pdf_bytes=pdf_sintetico("PDF A CANARIO-LATE-A"),
                notes=["Nota A CANARIO-LATE-A"],
            )
            self.assertEqual(started_a.status_code, 202)
            url_a = started_a.headers["location"]
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            # Mientras corre la colección A, existe exactamente su directorio temporal privado.
            self.assertEqual(len(list((root / "runs").glob("run-*"))), 1)

            # Revocación inmediata de A: rutas devuelven 404 al instante, pero el turno espera el drenaje (409).
            self.assertEqual((await client.delete(url_a, headers=owner)).status_code, 204)
            for route in (url_a, url_a + "/result", url_a + "/review", url_a + "/documents/D1", url_a + "/text-blocks/T1"):
                self.assertEqual((await client.get(route, headers=owner)).status_code, 404, route)
            busy = await self.start_collection(
                client, owner, pdf_bytes=pdf_sintetico("PDF B CANARIO-B"), notes=["Nota B CANARIO-B"],
            )
            self.assertEqual(busy.status_code, 409)
        finally:
            release.set()

        # Una vez drenado el trabajador, el resultado tardío se descarta, se borra el temporal de A y entra B.
        doble.respuesta = lambda payload: {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
            "propuestas": [{"valor": "15/06/2025", "bloques": ["1", "2"]}],
        })}}
        for _ in range(200):
            started_b = await self.start_collection(
                client, owner, pdf_bytes=pdf_sintetico("PDF B CANARIO-B"), notes=["Nota B CANARIO-B"],
            )
            if started_b.status_code != 409:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(started_b.status_code, 202, started_b.text)
        url_b = started_b.headers["location"]
        self.assertNotEqual(url_a, url_b)
        res_b = await self.wait_done(client, owner, url_b)
        self.assertEqual(res_b["fields"][0]["suggestions"][0]["displayValue"], "15/06/2025")
        self.assertNotIn("09/09/2029", json.dumps(res_b))
        self.assertNotIn("CANARIO-LATE-A", json.dumps(res_b))
        self.assertEqual((await client.get(url_a + "/result", headers=owner)).status_code, 404)
        self.assertEqual(len(list((root / "runs").glob("run-*"))), 1)
        self.assertEqual((await client.delete(url_b, headers=owner)).status_code, 204)
        self.assertFalse(list((root / "runs").glob("run-*")))

    async def test_t06_caida_y_reinicio_sobre_misma_raiz_privada_con_coleccion(self):
        with tempfile.TemporaryDirectory(prefix="cu04-123-crash-") as directory:
            base = Path(directory)
            temp_root = base / "runs"
            ready = base / "ready.json"
            with subprocess.Popen(
                [sys.executable, "-c", CRASH_COLLECTION_SERVER, str(temp_root), str(ready)],
                cwd=ROOT, stderr=subprocess.PIPE, text=True,
            ) as child:
                try:
                    for _ in range(500):
                        if ready.exists() or child.poll() is not None:
                            break
                        await asyncio.sleep(0.02)
                    if not ready.exists():
                        stderr = child.stderr.read() if child.poll() is not None else ""
                        self.fail(f"El servidor de colección no produjo resultado: {stderr}")
                    old_headers, old_url, old_sources = json.loads(ready.read_text(encoding="utf-8"))
                    self.assertEqual(len(list(temp_root.glob("run-*"))), 1)
                    other = create_app(temp_root=temp_root, settings_root=base / "preferences")
                    with self.assertRaisesRegex(RuntimeError, "Ya hay un servidor"):
                        async with other.router.lifespan_context(other):
                            self.fail("Un segundo proceso no debe abrir la raíz activa")
                finally:
                    child.kill()
                    child.wait(timeout=10)

            doble = OllamaDoble()
            restarted = create_app(
                temp_root=temp_root, settings_root=base / "preferences",
                ollama_transport=doble, ollama_asistida=True, collection_demo=True,
            )
            async with restarted.router.lifespan_context(restarted):
                self.assertFalse(list(temp_root.glob("run-*")))
                async with AsyncClient(transport=ASGITransport(app=restarted), base_url=HOST) as client:
                    # Credencial anterior -> 401 en todas las rutas.
                    for route in ("/api/presentation", old_url, old_url + "/result", old_url + "/review", *old_sources):
                        self.assertEqual((await client.get(route, headers=old_headers)).status_code, 401, route)
                    # Credencial nueva -> 404 en todas las rutas antiguas.
                    fresh = await self.open_session(client)
                    for route in (old_url, old_url + "/result", old_url + "/review", *old_sources):
                        self.assertEqual((await client.get(route, headers=fresh)).status_code, 404, route)

    async def test_t07_destinos_bloqueados_tras_corregir_cerrar_y_reabrir_con_control_positivo_pdf(self):
        _, client, owner, doble, _, _, redcap_calls = await self.setup_app(
            ollama_asistida=True, collection_demo=True, with_destinations=True,
        )
        canary_a = "CANARIO-T07-A-991"
        canary_b = "CANARIO-T07-B-992"

        def respond_t07(payload):
            content = payload["messages"][1]["content"]
            val = "10/01/2024" if canary_a in content else "20/02/2025"
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
                "propuestas": [{"valor": val, "bloques": ["1"]}],
            })}}

        doble.respuesta = respond_t07

        async def verify_blocked_destinations(url: str, version: int):
            for dest in ("csv", "redcap"):
                status = (await client.get(url + "/" + dest, headers=owner)).json()
                self.assertFalse(status["available"], dest)
                self.assertEqual(status["reason"], "text_review_only", dest)
            op_get = await client.get(url + "/redcap/operations/op-ficticia", headers=owner)
            self.assertEqual(op_get.status_code, 409)
            self.assertEqual(op_get.json()["detail"]["code"], "text_review_only")
            valid_posts = (
                ("/csv/preview", {"expectedVersion": version, "operation": "actualizacion",
                                  "context": {"record": "F001", "event": "basal"}, "identityConfirmed": True}),
                ("/csv/download", {"previewId": "a" * 32}),
                ("/redcap/preview", {"expectedVersion": version, "operation": "actualizacion",
                                     "context": {"record": "SYN-001", "event": synthetic.EVENT},
                                     "identityConfirmed": True}),
                ("/redcap/operations/op-ficticia/confirm", {"version": 0, "conflicts": []}),
                ("/redcap/operations/op-ficticia/reconcile", None),
            )
            for suffix, payload in valid_posts:
                blocked = (await client.post(url + suffix, headers=owner, json=payload)
                           if payload is not None else await client.post(url + suffix, headers=owner))
                self.assertEqual(blocked.status_code, 409, suffix)
                self.assertEqual(blocked.json()["detail"]["code"], "text_review_only", suffix)
            self.assertEqual(redcap_calls, [])

        # Ejecución A (texto asistido): corregir valor, verificar destinos bloqueados y cero llamadas.
        with self.assertLogs("cu04", level="INFO") as logs_a:
            started_a = await self.start_text(client, owner, f"Nota clínica sintética {canary_a}")
            self.assertEqual(started_a.status_code, 202, started_a.text)
            url_a = started_a.headers["location"]
            await self.wait_done(client, owner, url_a)
            corrected_a = await client.post(url_a + "/review/commands", headers=owner, json={
                "fieldId": FIELD, "expectedVersion": 0, "kind": "correct",
                "value": {"kind": "date_dmy", "value": "15/01/2024"},
            })
            self.assertEqual(corrected_a.status_code, 200, corrected_a.text)
            await verify_blocked_destinations(url_a, corrected_a.json()["review"]["version"])
            # Forzar un error con clave canaria y comprobar que no se filtra en respuesta ni logs.
            bad_a = await client.post("/api/executions/text", headers=owner, json={
                "schemaVersion": "1.1", "text": canary_a, "singlePatient": True,
                "fieldIds": [FIELD], canary_a: canary_a,
            })
            self.assertEqual(bad_a.status_code, 409)  # ocupada por A
            self.assertEqual((await client.delete(url_a, headers=owner)).status_code, 204)
            bad_key = await client.post("/api/executions/text", headers=owner, json={
                "schemaVersion": "1.1", "text": canary_a, "singlePatient": True,
                "fieldIds": [FIELD], canary_a: canary_a,
            })
            self.assertEqual(bad_key.status_code, 422)
            self.assertNotIn(canary_a, bad_key.text)
        self.assertNotIn(canary_a, "\n".join(logs_a.output))

        # Ejecución B (colección): reabrir, confirmar/corregir, verificar destinos bloqueados y cero llamadas.
        doble.respuesta = lambda payload: {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
            "propuestas": [{"valor": "20/02/2025", "bloques": ["1", "2"]}],
        })}}
        with self.assertLogs("cu04", level="INFO") as logs_b:
            started_b = await self.start_collection(
                client, owner, pdf_bytes=pdf_sintetico(f"Informe PDF {canary_b}"), notes=[f"Nota {canary_b}"],
            )
            self.assertEqual(started_b.status_code, 202, started_b.text)
            url_b = started_b.headers["location"]
            res_b = await self.wait_done(client, owner, url_b)
            sugg_b, = res_b["fields"][0]["suggestions"]
            confirmed_b = await client.post(url_b + "/review/commands", headers=owner, json={
                "fieldId": FIELD, "expectedVersion": 0, "kind": "confirm_suggestion",
                "suggestionOrigin": {"resultId": sugg_b["resultId"], "mentionId": sugg_b["mentionId"]},
            })
            self.assertEqual(confirmed_b.status_code, 200, confirmed_b.text)
            corrected_b = await client.post(url_b + "/review/commands", headers=owner, json={
                "fieldId": FIELD, "expectedVersion": 1, "kind": "correct",
                "value": {"kind": "date_dmy", "value": "25/02/2025"},
            })
            self.assertEqual(corrected_b.status_code, 200, corrected_b.text)
            await verify_blocked_destinations(url_b, corrected_b.json()["review"]["version"])
            self.assertEqual((await client.delete(url_b, headers=owner)).status_code, 204)
            bad_col = await client.post("/api/executions/sources", headers=owner, files=[
                ("selection", (None, json.dumps({"schemaVersion": "1.2", "singlePatient": True, "fieldIds": [FIELD], canary_b: 1}))),
                ("text", (None, json.dumps(canary_b))),
                ("text", (None, json.dumps("otra nota"))),
            ])
            self.assertEqual(bad_col.status_code, 422)
            self.assertNotIn(canary_b, bad_col.text)
        joined_b = "\n".join(logs_b.output)
        self.assertNotIn(canary_a, joined_b)
        self.assertNotIn(canary_b, joined_b)
        self.assertEqual(redcap_calls, [])

        # Control positivo: el PDF sintético históricamente autorizado conserva la disponibilidad CSV/REDCap.
        prefs = (await client.get("/api/settings/preferences", headers=owner)).json()
        prefs["inference"]["mode"] = "rules"
        self.assertEqual((await client.put("/api/settings/preferences", headers=owner, json=prefs)).status_code, 204)
        with patch("src.cu04.web.execution.ejecutar", return_value=synthetic.package()):
            started_pdf = await client.post("/api/executions", headers=owner, json={
                "exampleId": "seguimiento", "singlePatient": True, "fieldIds": ["tipo_tumor1"],
            })
            self.assertEqual(started_pdf.status_code, 202, started_pdf.text)
            url_pdf = started_pdf.headers["location"]
            await self.wait_done(client, owner, url_pdf)
        self.assertEqual((await client.post(url_pdf + "/review/commands", headers=owner, json={
            "fieldId": "usos_material", "expectedVersion": 0, "kind": "accept",
        })).status_code, 200)
        csv_status = (await client.get(url_pdf + "/csv", headers=owner)).json()
        redcap_status = (await client.get(url_pdf + "/redcap", headers=owner)).json()
        self.assertTrue(csv_status["available"])
        self.assertTrue(redcap_status["available"])
        preview = await client.post(url_pdf + "/csv/preview", headers=owner, json={
            "expectedVersion": 1, "operation": "actualizacion",
            "context": {"record": "F001", "event": "basal"}, "identityConfirmed": True,
        })
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual((await client.delete(url_pdf, headers=owner)).status_code, 204)


if __name__ == "__main__":
    unittest.main()
