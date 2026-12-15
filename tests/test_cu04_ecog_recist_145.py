"""Pruebas sintéticas TDD de #145 sobre el intérprete asistido v2 (PDF, texto y colecciones)."""

import asyncio
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04 import rcp
from src.cu04.config import load_config
from src.cu04.contracts import clinico
from src.cu04.contracts.integridad_clinica import ErrorCitaLiteral
from src.cu04.contracts.integridad_documental import ErrorIntegridad
from src.cu04.csv_export import SyntheticFormat
from src.cu04.diagnosticos import Codigo
from src.cu04.doc import leer_texto_pegado
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests import redcap_synthetic_server as redcap
from tests.fixtures.lote_145.casos import (
    CASO_ECOG_OTRO_EPISODIO,
    CASO_ECOG_RANGO_AMBIGUO,
    CASO_ECOG_SINTOMAS_SIN_ESCALA,
    CASO_ECOG_TRATAMIENTO_FOLFOX,
    CASO_ECOG_VALORACION_CLINICA,
    CASO_FAMILIAR_AJENO,
    CASO_MEDIDAS_SIN_RECIST,
    CASO_PROGRESION_406_SIN_RECIST_405,
    CASO_RECIST_FOLFOX_EVALUACION,
    CASO_RECIST_FOLFOX_TRATAMIENTO,
    CASO_RECIST_ORDEN_DUDOSO,
    CASO_RECIST_ORDEN_INEQUIVOCO_EVALUACIONES,
    CASO_RECIST_ORDEN_INEQUIVOCO_TRATAMIENTO,
    CASO_RECIST_OTRO_TRATAMIENTO,
    ECOG,
    EVOLUCION,
    OPCIONES_O8,
    OPCIONES_O12,
    RECIST,
    TUMOR_PILOTO,
)
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

LOTES = Path(__file__).resolve().parents[1] / "config" / "lotes"
CAMPOS_145 = (ECOG, RECIST)


def _aliases_por_subcadena(request: dict, fragmentos: tuple[str, ...]) -> list[str]:
    bloques = [pair for group in request["paginas"] for pair in group["bloques"]]
    seleccion = []
    for fragmento in fragmentos:
        alias = next(ident for ident, texto in bloques if fragmento in texto)
        if alias not in seleccion:
            seleccion.append(alias)
    return seleccion


class EcogRecist145AsistidaTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel="clinico:8b"),
            redcap=RedcapPreferences(),
        ))
        self.doble = OllamaDoble()
        self.destino = redcap.RedcapTransport()
        diccionario = load_config(LOTES, piloto=json.loads(load_fixtures()[CONFIG]))
        destino = replace(redcap.config(self.destino, enable_creation=True),
                          dictionary_ref=diccionario["dictionary_ref"])
        csv = SyntheticFormat(
            "ficticio", ("actualizacion", "alta"), (("record", "demo_id"),),
            tuple((campo, campo) for campo in (*CAMPOS_145, EVOLUCION, TUMOR_PILOTO)), (),
        )
        app = create_app(
            temp_root=root / "runs", settings_root=root / "settings", upload_lots=LOTES,
            ollama_transport=self.doble, csv_format=csv, redcap_config=destino,
            collection_demo=True, ollama_asistida=True,
        )
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
        ))
        self.headers = await self.nueva_sesion()

    async def nueva_sesion(self) -> dict[str, str]:
        session = await self.client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        self.assertEqual(session.status_code, 201, session.text)
        return {"Origin": HOST, "Authorization": "Bearer " + session.json()["token"]}

    async def get(self, url: str) -> dict:
        response = await self.client.get(url, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def command(self, url: str, field: str, version: int, **payload) -> dict:
        response = await self.client.post(url + "/review/commands", headers=self.headers, json={
            "fieldId": field, "expectedVersion": version, **payload,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def confirm(self, url: str, field: str, suggestion: dict, version: int) -> dict:
        return await self.command(url, field, version, kind="confirm_suggestion", suggestionOrigin={
            "resultId": suggestion["resultId"], "mentionId": suggestion["mentionId"],
        })

    async def execute(self, mode: str, fields: tuple[str, ...] | list[str], *,
                      pdf_text: str, note_text: str | None = None,
                      resolver) -> tuple[str, dict, list[dict]]:
        self.doble.chats.clear()

        def respond(payload):
            request = json.loads(payload["messages"][1]["content"])
            proposals = resolver(request)
            return {"done": True, "done_reason": "stop",
                    "message": {"content": json.dumps({"propuestas": proposals})}}

        self.doble.respuesta = respond
        selection = {"singlePatient": True, "fieldIds": list(fields)}
        if mode == "texto":
            texto = note_text if note_text is not None else pdf_text
            response = await self.client.post("/api/executions/text", headers=self.headers, json={
                "schemaVersion": "1.1", "text": texto, **selection,
            })
        elif mode == "pdf":
            pdf = ("files", ("sintetico.pdf", pdf_sintetico(pdf_text), "application/pdf"))
            response = await self.client.post("/api/executions/uploads", headers=self.headers,
                                              data={"selection": json.dumps(selection)}, files=[pdf])
        else:
            selection["schemaVersion"] = "1.2"
            pdf = ("files", ("sintetico.pdf", pdf_sintetico(pdf_text), "application/pdf"))
            note = ("text", (None, json.dumps(note_text if note_text is not None else pdf_text)))
            sources = [pdf, note] if mode == "pdf-texto" else [note, pdf]
            response = await self.client.post("/api/executions/sources", headers=self.headers,
                                              files=[("selection", (None, json.dumps(selection))), *sources])
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        async with asyncio.timeout(10):
            while (state := await self.get(url))["state"] in ("recibida", "en_curso"):
                await asyncio.sleep(0.01)
        self.assertIn(state["state"], ("completada", "completada_con_incidencias"), state)
        result = await self.get(url + "/result")
        requests = [json.loads(chat["messages"][1]["content"]) for chat in self.doble.chats]
        return url, result, requests

    async def assert_blocked_destinations(self, url: str, version: int, mode: str) -> None:
        """Verifica todas las rutas vigentes de CSV y REDCap según modalidad (#143 y #123)."""
        es_texto = mode != "pdf"
        expected_csv = "text_review_only" if es_texto else "csv_experimental"
        expected_redcap = "text_review_only" if es_texto else "redcap_incompatible_review"

        csv_status = await self.get(url + "/csv")
        self.assertFalse(csv_status["available"])
        self.assertEqual(csv_status["reason"], expected_csv)

        redcap_status = await self.get(url + "/redcap")
        self.assertFalse(redcap_status["available"])
        self.assertEqual(redcap_status["reason"], expected_redcap)

        for operation in ("actualizacion", "alta"):
            for destination, expected in (("csv", expected_csv), ("redcap", expected_redcap)):
                preview = await self.client.post(url + f"/{destination}/preview", headers=self.headers, json={
                    "expectedVersion": version, "operation": operation,
                    "identityConfirmed": True, "context": {"record": "SYN-001", "event": redcap.EVENT},
                })
                self.assertEqual(preview.status_code, 409, preview.text)
                self.assertEqual(preview.json()["detail"]["code"], expected)

        download = await self.client.post(url + "/csv/download", headers=self.headers, json={"previewId": "A" * 32})
        self.assertEqual(download.status_code, 409, download.text)
        self.assertEqual(download.json()["detail"]["code"], expected_csv)

        expected_op_status = 409 if es_texto else 404
        expected_op_code = "text_review_only" if es_texto else "not_found"
        op_get = await self.client.get(url + "/redcap/operations/op-ficticia", headers=self.headers)
        self.assertEqual(op_get.status_code, expected_op_status, op_get.text)
        self.assertEqual(op_get.json()["detail"]["code"], expected_op_code)

        for suffix, payload in (
            ("/redcap/operations/op-ficticia/confirm", {"version": 0, "conflicts": []}),
            ("/redcap/operations/op-ficticia/reconcile", None),
        ):
            op_post = (await self.client.post(url + suffix, headers=self.headers, json=payload)
                       if payload is not None else await self.client.post(url + suffix, headers=self.headers))
            self.assertEqual(op_post.status_code, expected_op_status, op_post.text)
            self.assertEqual(op_post.json()["detail"]["code"], expected_op_code)

        self.assertFalse(self.destino.read_count or self.destino.writes or self.destino.creations)

    async def test_catalogo_expone_341_y_405_y_preserva_inventario_y_piloto(self):
        for suffix in ("", "?version=1.1", "?version=1.2"):
            presentation = await self.get("/api/presentation" + suffix)
            self.assertEqual(
                presentation["fieldIds"],
                ["tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"],
            )
            for campo_id in CAMPOS_145:
                self.assertIn(campo_id, presentation["uploadFieldIds"])
                self.assertEqual(presentation["uploadFieldIds"].count(campo_id), 1)
                self.assertNotIn(campo_id, presentation["fieldIds"])
            filas_historicas = [campo for grupo in presentation["catalog"] for campo in grupo["fields"]
                                if campo["row"] is not None]
            self.assertEqual(len(filas_historicas), 75)
            tratamiento = next(group for group in presentation["catalog"] if group["name"] == "Tratamiento del Tumor")
            por_id = {field["id"]: field for field in tratamiento["fields"]}
            self.assertEqual(
                (por_id[ECOG]["row"], por_id[ECOG]["label"], por_id[ECOG]["available"], por_id[ECOG]["status"]),
                (341, "ECOG", True, "experimental"),
            )
            self.assertEqual(
                (por_id[RECIST]["row"], por_id[RECIST]["label"], por_id[RECIST]["available"], por_id[RECIST]["status"]),
                (405, "Recist", True, "experimental"),
            )
            self.assertEqual(
                (por_id[EVOLUCION]["row"], por_id[EVOLUCION]["available"], por_id[EVOLUCION]["status"]),
                (406, True, "experimental"),
            )

        # El piloto histórico con MotorReglasPiloto permanece intacto.
        prefs = await self.get("/api/settings/preferences")
        prefs["inference"]["mode"] = "rules"
        self.assertEqual(
            (await self.client.put("/api/settings/preferences", headers=self.headers, json=prefs)).status_code, 204,
        )
        started = await self.client.post("/api/executions", headers=self.headers, json={
            "exampleId": "seguimiento", "singlePatient": True,
            "fieldIds": ["tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"],
        })
        self.assertEqual(started.status_code, 202, started.text)
        url = started.headers["location"]
        try:
            async with asyncio.timeout(10):
                while (state := await self.get(url))["state"] in ("recibida", "en_curso"):
                    await asyncio.sleep(0.01)
            self.assertEqual(state["state"], "completada")
            pilot_fields = {f["id"]: f["value"] for f in (await self.get(url + "/result"))["fields"]}
            self.assertEqual(pilot_fields, {
                "tipo_tumor1": 1,
                "tipo_de_tratamiento1": [2],
                "fecha_ultimo_seguimiento_l": "12/05/2024",
            })
        finally:
            await self.client.delete(url, headers=self.headers)

    async def test_ecog_previo_vs_posterior_y_seleccion_mixta_con_piloto_en_todas_las_modalidades(self):
        completo = f"{CASO_ECOG_VALORACION_CLINICA}\n{CASO_ECOG_TRATAMIENTO_FOLFOX}"
        seleccion = (ECOG, TUMOR_PILOTO)

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                def resolver(request):
                    vid = request["variable"]["id"]
                    if vid == ECOG:
                        return [{"valor": "1", "bloques": _aliases_por_subcadena(request, ("ECOG 1", "FOLFOX"))}]
                    return [{"valor": "Sólido", "bloques": _aliases_por_subcadena(request, ("adenocarcinoma de colon",))}]

                url, result, requests = await self.execute(
                    mode, seleccion,
                    pdf_text=CASO_ECOG_VALORACION_CLINICA if mode in ("pdf-texto", "texto-pdf") else completo,
                    note_text=CASO_ECOG_TRATAMIENTO_FOLFOX if mode in ("pdf-texto", "texto-pdf") else completo,
                    resolver=resolver,
                )
                try:
                    self.assertCountEqual([r["variable"]["id"] for r in requests], seleccion)
                    for request, chat in zip(requests, self.doble.chats, strict=True):
                        vid = request["variable"]["id"]
                        instrucciones = chat["messages"][0]["content"]
                        self.assertEqual(set(chat["format"]["properties"]), {"propuestas"})
                        self.assertEqual(chat["format"]["properties"]["propuestas"]["maxItems"], 1)
                        self.assertEqual(set(request), {"variable", "paginas"})
                        if vid == TUMOR_PILOTO:
                            self.assertIn("Evalúa la evidencia en dos pasos", instrucciones)
                        else:
                            self.assertNotIn("Evalúa la evidencia en dos pasos", instrucciones)
                            enum_o8 = chat["format"]["properties"]["propuestas"]["items"]["properties"]["valor"]["enum"]
                            self.assertEqual(enum_o8, list(OPCIONES_O8.values()))

                    ecog_var = next(r["variable"] for r in requests if r["variable"]["id"] == ECOG)
                    alcance = ecog_var["criterios"]["clinical_scope"].casefold()
                    self.assertIn("fluoropirimidinas", (ecog_var["ambito_temporal"] or "").casefold())
                    self.assertIn("fluoropirimidinas", alcance)
                    self.assertIn("previo", alcance)
                    self.assertIn("síntomas", alcance)
                    self.assertNotIn("motivo_contextual", alcance)
                    self.assertNotIn("seleccion_temporal_pendiente", alcance)

                    campos = {field["id"]: field for field in result["fields"]}
                    for campo_id in seleccion:
                        self.assertIsNone(campos[campo_id]["value"])
                        self.assertEqual(campos[campo_id]["clinicalState"], "ambiguo_o_insuficiente")
                        self.assertEqual(campos[campo_id]["preparationState"], "pendiente")
                        sugerencia, = campos[campo_id]["suggestions"]
                        self.assertTrue(sugerencia["reviewRequired"])
                        self.assertTrue(sugerencia["sourceBlocks"])

                    self.assertEqual(campos[ECOG]["visibility"],
                                     "Sin condición de visibilidad definida" if "-" in mode else None)
                    self.assertEqual(campos[ECOG]["editor"]["kind"], "radio")
                    self.assertEqual(campos[ECOG]["editor"]["options"], OPCIONES_O8)
                    self.assertEqual(campos[ECOG]["suggestions"][0]["value"], 1)
                    self.assertEqual(campos[ECOG]["suggestions"][0]["displayValue"], "1")
                    if mode in ("pdf-texto", "texto-pdf"):
                        tipos = {b["kind"] for b in campos[ECOG]["suggestions"][0]["sourceBlocks"]}
                        self.assertEqual(tipos, {"pdf", "texto"})

                    otro = await self.nueva_sesion()
                    if mode != "pdf":
                        self.assertEqual((await self.client.get(url + "/text-blocks/T1", headers=otro)).status_code, 404)
                        original_txt = await self.client.get(url + "/text-blocks/T1", headers=self.headers)
                        self.assertEqual(original_txt.status_code, 200)
                    if mode != "texto":
                        self.assertEqual((await self.client.get(url + "/documents/D1", headers=otro)).status_code, 404)
                        original_pdf = await self.client.get(url + "/documents/D1", headers=self.headers)
                        self.assertEqual(original_pdf.status_code, 200)

                    confirmado = (await self.confirm(url, ECOG, campos[ECOG]["suggestions"][0], 0))["review"]
                    self.assertEqual(confirmado["reviewedSet"]["assignments"], [])
                    self.assertEqual(confirmado["decisions"][-1]["value"], {"kind": "code", "value": "1"})

                    corregido = (await self.command(
                        url, ECOG, 1, kind="correct", value={"kind": "code", "value": "0"},
                    ))["review"]
                    self.assertEqual(corregido["reviewedSet"]["assignments"], [])
                    self.assertEqual(corregido["decisions"][-1]["value"], {"kind": "code", "value": "0"})
                    await self.assert_blocked_destinations(url, corregido["version"], mode)
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_ecog_otro_episodio_sintomas_y_rango_ambiguo_se_abstienen(self):
        casos = (
            ("otro_episodio", CASO_ECOG_OTRO_EPISODIO),
            ("sintomas_karnofsky", CASO_ECOG_SINTOMAS_SIN_ESCALA),
            ("rango_ambiguo", CASO_ECOG_RANGO_AMBIGUO),
        )
        for etiqueta, texto in casos:
            for mode in ("pdf", "texto"):
                with self.subTest(caso=etiqueta, mode=mode):
                    url, result, requests = await self.execute(
                        mode, (ECOG,), pdf_text=texto, note_text=texto, resolver=lambda _r: [],
                    )
                    try:
                        self.assertEqual(len(requests), 1)
                        campo, = result["fields"]
                        self.assertIsNone(campo["value"])
                        self.assertEqual(campo["suggestions"], [])
                        self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
                        self.assertEqual(campo["preparationState"], "pendiente")
                        review = await self.get(url + "/review")
                        self.assertEqual(review["reviewedSet"]["assignments"], [])
                    finally:
                        await self.client.delete(url, headers=self.headers)

    async def test_recist_folfox_vs_otro_tratamiento_y_aislamiento_frente_a_406(self):
        # 1) RECIST explícito asociado a FOLFOX en las cuatro modalidades.
        completo = f"{CASO_RECIST_FOLFOX_TRATAMIENTO}\n{CASO_RECIST_FOLFOX_EVALUACION}"
        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                url, result, requests = await self.execute(
                    mode, (RECIST,),
                    pdf_text=CASO_RECIST_FOLFOX_TRATAMIENTO if mode in ("pdf-texto", "texto-pdf") else completo,
                    note_text=CASO_RECIST_FOLFOX_EVALUACION if mode in ("pdf-texto", "texto-pdf") else completo,
                    resolver=lambda r: [{
                        "valor": "Partial response",
                        "bloques": _aliases_por_subcadena(r, ("4 ciclos administrados", "Partial response")),
                    }],
                )
                try:
                    self.assertEqual(len(requests), 1)
                    chat, = self.doble.chats
                    self.assertEqual(chat["format"]["properties"]["propuestas"]["maxItems"], 1)
                    enum_o12 = chat["format"]["properties"]["propuestas"]["items"]["properties"]["valor"]["enum"]
                    self.assertEqual(enum_o12, list(OPCIONES_O12.values()))

                    recist_var = requests[0]["variable"]
                    alcance = recist_var["criterios"]["clinical_scope"].casefold()
                    self.assertIn("fluoropirimidinas", (recist_var["ambito_temporal"] or "").casefold())
                    self.assertIn("recist", alcance)
                    self.assertIn("primera", alcance)
                    self.assertIn("406", alcance)
                    self.assertNotIn("motivo_contextual", alcance)

                    campo, = result["fields"]
                    self.assertIsNone(campo["value"])
                    self.assertEqual(campo["visibility"],
                                     "Sin condición de visibilidad definida" if "-" in mode else None)
                    self.assertEqual(campo["editor"]["kind"], "dropdown")
                    self.assertEqual(campo["editor"]["options"], OPCIONES_O12)
                    sugerencia, = campo["suggestions"]
                    self.assertEqual((sugerencia["value"], sugerencia["displayValue"]), (2, "Partial response"))
                    if mode in ("pdf-texto", "texto-pdf"):
                        self.assertEqual({b["kind"] for b in sugerencia["sourceBlocks"]}, {"pdf", "texto"})

                    confirmado = (await self.confirm(url, RECIST, sugerencia, 0))["review"]
                    self.assertEqual(confirmado["reviewedSet"]["assignments"], [])
                    self.assertEqual(confirmado["decisions"][-1]["value"], {"kind": "code", "value": "2"})
                    await self.assert_blocked_destinations(url, confirmado["version"], mode)
                finally:
                    await self.client.delete(url, headers=self.headers)

        # 2) RECIST de otro tratamiento sin fluoropirimidinas y medidas de lesiones sin RECIST -> abstención.
        for etiqueta, texto in (
            ("otro_tratamiento", CASO_RECIST_OTRO_TRATAMIENTO),
            ("medidas_sin_recist", CASO_MEDIDAS_SIN_RECIST),
        ):
            with self.subTest(caso=etiqueta):
                url, result, _ = await self.execute(
                    "pdf", (RECIST, EVOLUCION), pdf_text=texto, resolver=lambda _r: [],
                )
                try:
                    campos = {f["id"]: f for f in result["fields"]}
                    self.assertEqual(campos[RECIST]["suggestions"], [])
                    self.assertEqual(campos[EVOLUCION]["suggestions"], [])
                finally:
                    await self.client.delete(url, headers=self.headers)

        # 3) No confundir 405 (recist) con 406 (evolucion_cancer): progresión evolutiva sin RECIST explícito.
        url, result, _ = await self.execute(
            "texto", (RECIST, EVOLUCION),
            pdf_text=CASO_PROGRESION_406_SIN_RECIST_405, note_text=CASO_PROGRESION_406_SIN_RECIST_405,
            resolver=lambda r: (
                [{"valor": "Progresión", "bloques": ["1"]}] if r["variable"]["id"] == EVOLUCION else []
            ),
        )
        try:
            formatos = {json.loads(c["messages"][1]["content"])["variable"]["id"]: c["format"]
                        for c in self.doble.chats}
            self.assertEqual(formatos[RECIST]["properties"]["propuestas"]["maxItems"], 1)
            self.assertNotIn("maxItems", formatos[EVOLUCION]["properties"]["propuestas"])
            campos = {f["id"]: f for f in result["fields"]}
            self.assertEqual(campos[RECIST]["suggestions"], [])
            self.assertEqual(campos[EVOLUCION]["suggestions"][0]["displayValue"], "Progresión")
        finally:
            await self.client.delete(url, headers=self.headers)

    async def test_recist_varias_evaluaciones_orden_inequivoco_vs_orden_dudoso_y_limite_max_items(self):
        # 1) Varias evaluaciones RECIST en orden inequívoco -> primera evaluación según criterio de Ceres.
        completo = f"{CASO_RECIST_ORDEN_INEQUIVOCO_TRATAMIENTO}\n{CASO_RECIST_ORDEN_INEQUIVOCO_EVALUACIONES}"
        for mode in ("pdf", "pdf-texto"):
            with self.subTest(mode=mode):
                url, result, _ = await self.execute(
                    mode, (RECIST,),
                    pdf_text=CASO_RECIST_ORDEN_INEQUIVOCO_TRATAMIENTO if mode == "pdf-texto" else completo,
                    note_text=CASO_RECIST_ORDEN_INEQUIVOCO_EVALUACIONES if mode == "pdf-texto" else None,
                    resolver=lambda r: [{
                        "valor": "Partial response",
                        "bloques": _aliases_por_subcadena(r, ("FOLFOX", "10/04/2024")),
                    }],
                )
                try:
                    campo, = result["fields"]
                    sugerencia, = campo["suggestions"]
                    self.assertEqual((sugerencia["value"], sugerencia["displayValue"]), (2, "Partial response"))
                    self.assertTrue(sugerencia["reviewRequired"])
                finally:
                    await self.client.delete(url, headers=self.headers)

        # 2) Varias evaluaciones RECIST en orden o atribución dudosos -> pendiente (abstención).
        url, result, _ = await self.execute(
            "texto", (RECIST,), pdf_text=CASO_RECIST_ORDEN_DUDOSO, note_text=CASO_RECIST_ORDEN_DUDOSO,
            resolver=lambda _r: [],
        )
        try:
            campo, = result["fields"]
            self.assertEqual(campo["suggestions"], [])
            self.assertIsNone(campo["value"])
            self.assertEqual(campo["preparationState"], "pendiente")
        finally:
            await self.client.delete(url, headers=self.headers)

        # 3) Si un modelo incumple maxItems=1 en 341 o 405, se rechaza por formato sin elegir arbitrariamente.
        for campo_id, primera, segunda in (
            (ECOG, "1", "2"),
            (RECIST, "Partial response", "Progressive disease"),
        ):
            with self.subTest(campo=campo_id):
                url, result, _ = await self.execute(
                    "texto", (campo_id,), pdf_text=CASO_RECIST_ORDEN_DUDOSO, note_text=CASO_RECIST_ORDEN_DUDOSO,
                    resolver=lambda _r, a=primera, b=segunda: [
                        {"valor": a, "bloques": ["1"]},
                        {"valor": b, "bloques": ["1"]},
                    ],
                )
                try:
                    campo, = result["fields"]
                    self.assertEqual(campo["suggestions"], [])
                    self.assertIsNone(campo["value"])
                    self.assertIn(Codigo.FORMATO, {i["code"] for i in result["issues"]})
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_citas_recortadas_o_ajenas_referencias_invalidas_y_aislamiento_123(self):
        # 1) Atribución familiar/ajena -> abstención en 341 y 405.
        url, result, _ = await self.execute(
            "pdf", CAMPOS_145, pdf_text=CASO_FAMILIAR_AJENO, resolver=lambda _r: [],
        )
        try:
            campos = {f["id"]: f for f in result["fields"]}
            self.assertEqual(campos[ECOG]["suggestions"], [])
            self.assertEqual(campos[RECIST]["suggestions"], [])
        finally:
            await self.client.delete(url, headers=self.headers)

        # 2) El bloque original completo se conserva sin recorte para detectar sospechas en revisión humana.
        sospecha = "Paciente con tumor de colon previo a FOLFOX: se sospecha ECOG 1 pendiente de confirmar."
        url, result, _ = await self.execute(
            "texto", (ECOG,), pdf_text=sospecha, note_text=sospecha,
            resolver=lambda _r: [{"valor": "1", "bloques": ["1"]}],
        )
        try:
            campo, = result["fields"]
            self.assertIsNone(campo["value"])
            self.assertTrue(campo["suggestions"][0]["reviewRequired"])
            original = (await self.get(url + "/text-blocks/T1"))["text"]
            self.assertIn("se sospecha ECOG 1 pendiente de confirmar", original)
            vacio = (await self.command(url, ECOG, 0, kind="leave_empty"))["review"]
            self.assertEqual(vacio["reviewedSet"]["assignments"], [])
        finally:
            await self.client.delete(url, headers=self.headers)

        # 3) Selección parcial con referencias inválidas o categorías fuera de O8/O12 -> rechazo y 422 al confirmar.
        casos_invalidos = (
            (ECOG, [{"valor": "1", "bloques": ["99"]}], Codigo.PISTA_REFERENCIA),
            (RECIST, [{"valor": "Partial response", "bloques": ["1", "1"]}], Codigo.PISTA_REFERENCIA),
            (ECOG, [{"valor": "6", "bloques": ["1"]}], Codigo.CATEGORIA),
            (RECIST, [{"valor": "Recidiva", "bloques": ["1"]}], Codigo.CATEGORIA),
        )
        for campo_id, propuestas, codigo_esperado in casos_invalidos:
            with self.subTest(campo=campo_id, propuestas=propuestas):
                url, result, requests = await self.execute(
                    "texto", (campo_id,), pdf_text="Nota sintética de control.", note_text="Nota sintética de control.",
                    resolver=lambda _r, p=propuestas: p,
                )
                try:
                    self.assertEqual([r["variable"]["id"] for r in requests], [campo_id])
                    campo, = result["fields"]
                    self.assertEqual(campo["suggestions"], [])
                    self.assertIn(codigo_esperado, {i["code"] for i in result["issues"]})
                    rejected = await self.client.post(url + "/review/commands", headers=self.headers, json={
                        "fieldId": campo_id, "expectedVersion": 0, "kind": "confirm_suggestion",
                        "suggestionOrigin": {"resultId": "C1", "mentionId": "M1"},
                    })
                    self.assertEqual(rejected.status_code, 422)
                finally:
                    await self.client.delete(url, headers=self.headers)

        # 4) Aislamiento/privacidad #123: clave extra inválida con canario no se filtra en respuesta ni logs.
        canary = "CANARIO-145-PRIVACIDAD-771"
        with self.assertLogs("cu04", level="INFO") as captured:
            # Emitimos un registro inocuo para garantizar al menos un log en el contexto si 422 corta antes.
            import logging
            logging.getLogger("cu04").info("control_privacidad_145")
            bad = await self.client.post("/api/executions/text", headers=self.headers, json={
                "schemaVersion": "1.1", "text": canary, "singlePatient": True,
                "fieldIds": [ECOG], canary: canary,
            })
            self.assertEqual(bad.status_code, 422)
            self.assertNotIn(canary, bad.text)
        self.assertNotIn(canary, "\n".join(captured.output))


class ContratosClinicosYCorrespondencias145Test(unittest.TestCase):
    def test_rechazo_cita_recortada_sujeto_ajeno_y_alias_recist_en_espanol(self):
        piloto = json.loads(load_fixtures()[CONFIG])
        configuracion = load_config(LOTES, piloto=piloto)
        por_id = {f["id"]: f for f in configuracion["fields"]}
        self.assertIn(ECOG, por_id)
        self.assertIn(RECIST, por_id)

        texto = "Evaluación RECIST 1.1 del episodio con FOLFOX: respuesta parcial."
        doc = leer_texto_pegado(texto, True)
        definiciones = {c["id"]: c for c in configuracion["clinical"]}

        def construir_salida(fin: int, fragmento: str, sujeto: str = "paciente", valor: str = "respuesta parcial"):
            return {
                "esquema": "CLI-001", "version_esquema": "1.2", "modalidad": "texto_pegado",
                "entrada_documental_id": doc.id, "resultados": [{
                    "id": "C1", "variable_id": RECIST,
                    "definicion_ref": definiciones[RECIST]["reference"],
                    "ambito_temporal": definiciones[RECIST]["temporal_scope"],
                    "estado": "respaldado",
                    "cobertura": {
                        "desenlace_busqueda": "terminada",
                        "bloques_evaluados": [{"bloque_id": "T1"}], "bloques_parciales": [],
                    },
                    "menciones": [{
                        "id": "M1", "rol": "candidato", "polaridad": "afirmada", "sujeto": sujeto,
                        "valor": valor,
                        "evidencias": [{
                            "referencia": {"bloque_id": "T1", "inicio": 0, "fin": fin},
                            "fragmento": fragmento, "aporta": ["mencion"],
                        }],
                    }],
                }],
            }

        # 1) Cita recortada / desalineada con el intervalo -> ErrorCitaLiteral; bloque ajeno -> ErrorIntegridad.
        with self.assertRaises(ErrorCitaLiteral):
            clinico.desde_datos(construir_salida(len(texto) - 1, texto), doc)
        ajena = construir_salida(len(texto), texto)
        ajena["resultados"][0]["menciones"][0]["evidencias"][0]["referencia"] = {
            "bloque_id": "T9", "inicio": 0, "fin": len(texto),
        }
        with self.assertRaises(ErrorIntegridad):
            clinico.desde_datos(ajena, doc)

        # 2) Mención atribuida a familiar -> no prepara valor ni proyecta sugerencia en RCP.
        salida_familiar = clinico.desde_datos(construir_salida(len(texto), texto, sujeto="familiar"), doc)
        prep_familiar, _ = rcp.preparar(doc, salida_familiar, configuracion, field_ids=frozenset({RECIST}))
        self.assertIsNone(prep_familiar.campos[0].valor_preparado)

        # 3) Mención explícita del paciente con alias en español -> prepara código 2 (Partial response).
        salida_paciente = clinico.desde_datos(construir_salida(len(texto), texto, sujeto="paciente"), doc)
        prep_paciente, _ = rcp.preparar(doc, salida_paciente, configuracion, field_ids=frozenset({RECIST}))
        self.assertEqual(prep_paciente.campos[0].valor_preparado, 2)


if __name__ == "__main__":
    unittest.main()
