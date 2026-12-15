import json
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from tests.coleccion_sintetica import FILENAME, NOTE, pdf_fixture
from tests.test_cu04_ollama import HOST


class WebEntrypointTest(unittest.TestCase):
    def test_arranque_activa_lotes_solo_por_configuracion_del_servidor(self):
        for value in ("", "/tmp/cu04-lotes-ficticios"):
            with (patch.dict("os.environ", {"CU04_UPLOAD_LOTS": value}),
                  patch("src.cu04.web.create_app") as create,
                  patch("sys.argv", ["cu04.web"]), patch("uvicorn.run")):
                run_module("src.cu04.web.__main__", run_name="__main__")
                self.assertEqual(create.call_args.kwargs.get("upload_lots"), Path(value) if value else None)


class ArranqueHibridoTest(unittest.IsolatedAsyncioTestCase):
    async def test_modo_hibrido_publica_catalogo_y_exige_ollama_local(self):
        raiz = Path(self.enterContext(TemporaryDirectory()))
        with (patch.dict("os.environ", {"CU04_UPLOAD_LOTS": ""}),
              patch("sys.argv", ["cu04.web", "--modo", "hibrido"]),
              patch("src.cu04.web.default_root", return_value=raiz / "runs"),
              patch("src.cu04.web.default_settings_root", return_value=raiz / "settings"),
              patch("uvicorn.run") as server):
            run_module("src.cu04.web.__main__", run_name="__main__")
        app, = server.call_args.args
        self.assertEqual(server.call_args.kwargs["host"], "127.0.0.1")
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
        ) as client:
            session = await client.post("/api/session", headers={"X-CU04-Session": "new"})
            self.assertEqual(session.status_code, 201)
            auth = {"Authorization": "Bearer " + session.json()["token"]}
            v11 = await client.get("/api/presentation?version=1.1", headers=auth)
            self.assertEqual(v11.headers.get("X-CU04-Presentation-Version"), "1.2")
            v12 = await client.get("/api/presentation?version=1.2", headers=auth)
            presentation = v12.json()
            self.assertEqual(presentation["collection"]["maxNotes"], 4)
            self.assertIn("recist", presentation["uploadFieldIds"])
            self.assertFalse(presentation["incorporationEnabled"])
            response = await client.post("/api/executions/sources", headers=auth, files=[
                ("selection", (None, json.dumps({
                    "schemaVersion": "1.2", "singlePatient": True, "fieldIds": ["recist"],
                }))),
                ("files", (FILENAME, pdf_fixture(), "application/pdf")),
                ("text", (None, json.dumps(NOTE))),
            ])
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["detail"]["code"], "local_model_required")
