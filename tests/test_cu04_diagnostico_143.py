"""Pruebas sintéticas de #143 sobre el intérprete asistido v2 (PDF, texto y colecciones)."""

import asyncio
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04.config import load_config
from src.cu04.csv_export import SyntheticFormat
from src.cu04.diagnosticos import Codigo
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests import redcap_synthetic_server as redcap
from tests.fixtures.lote_101.casos import (
    CASO_BRCA1_Y_APC_VUS,
    CASO_DOS_TUMORES_AMBOS_FP,
    CASO_DOS_TUMORES_UN_FOLFOX_DIAGNOSTICO,
    CASO_DOS_TUMORES_UN_FOLFOX_TRATAMIENTO,
    CASO_FAMILIAR,
    CASO_METASTASIS,
    CASO_SOMATICA,
    CASO_VUS_UNICA,
    EDAD,
    GENES,
    GERMINAL,
    OPCIONES_O7,
    PRIMARIO,
    SEGUNDO_PRIMARIO,
)
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_texto import FIELD
from tests.test_cu04_upload import pdf_sintetico

LOTES = Path(__file__).resolve().parents[1] / "config" / "lotes"
CAMPOS_143 = (GERMINAL, GENES, EDAD, PRIMARIO, SEGUNDO_PRIMARIO)


def _aliases_por_subcadena(request: dict, fragmentos: tuple[str, ...]) -> list[str]:
    bloques = [pair for group in request["paginas"] for pair in group["bloques"]]
    seleccion = []
    for fragmento in fragmentos:
        alias = next(ident for ident, texto in bloques if fragmento in texto)
        if alias not in seleccion:
            seleccion.append(alias)
    return seleccion


class Diagnostico143AsistidaTest(unittest.IsolatedAsyncioTestCase):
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
            tuple((campo, campo) for campo in (*CAMPOS_143, FIELD)), (),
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
            text = note_text if note_text is not None else pdf_text
            response = await self.client.post("/api/executions/text", headers=self.headers, json={
                **selection, "schemaVersion": "1.1", "text": text,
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
        expected_code = {
            "pdf": {"redcap": "redcap_incompatible_review", "csv": "csv_experimental"},
            "texto": {"redcap": "text_review_only", "csv": "text_review_only"},
            "pdf-texto": {"redcap": "text_review_only", "csv": "text_review_only"},
            "texto-pdf": {"redcap": "text_review_only", "csv": "text_review_only"},
        }[mode]
        for destination in ("redcap", "csv"):
            response = await self.client.post(url + f"/{destination}/preview", headers=self.headers, json={
                "expectedVersion": version, "operation": "actualizacion",
                "identityConfirmed": True, "context": {"record": "SYN-143", "event": "basal_arm_1"},
            })
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(response.json()["detail"]["code"], expected_code[destination])
        download = await self.client.post(url + "/csv/download", headers=self.headers, json={"previewId": "A" * 32})
        self.assertEqual(download.status_code, 409, download.text)
        self.assertEqual(download.json()["detail"]["code"], expected_code["csv"])
        self.assertFalse(self.destino.read_count or self.destino.writes or self.destino.creations)

    async def test_catalogo_expone_339_y_conserva_inventario_y_piloto(self):
        presentation = await self.get("/api/presentation?version=1.1")
        self.assertIn(SEGUNDO_PRIMARIO, presentation["uploadFieldIds"])
        self.assertEqual(presentation["uploadFieldIds"].count(SEGUNDO_PRIMARIO), 1)
        self.assertNotIn(SEGUNDO_PRIMARIO, presentation["fieldIds"])
        filas_historicas = [campo for grupo in presentation["catalog"] for campo in grupo["fields"]
                            if campo["row"] is not None]
        self.assertEqual(len(filas_historicas), 75)
        tratamiento = next(group for group in presentation["catalog"] if group["name"] == "Tratamiento del Tumor")
        fila_339 = next(field for field in tratamiento["fields"] if field["id"] == SEGUNDO_PRIMARIO)
        self.assertEqual((fila_339["row"], fila_339["label"], fila_339["available"], fila_339["status"]),
                         (339, "Localización tumor", True, "experimental"))

    async def test_brca1_patogenica_y_apc_vus_distintos_en_todas_las_modalidades(self):
        seguimiento = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024."
        completo = f"{seguimiento}\n{CASO_BRCA1_Y_APC_VUS}"
        seleccion = (GERMINAL, GENES, FIELD)

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                def resolver(request):
                    vid = request["variable"]["id"]
                    if vid == GERMINAL:
                        return [{"valor": "Sí", "bloques": _aliases_por_subcadena(request, ("BRCA1",))}]
                    if vid == GENES:
                        return [{"valor": "BRCA1", "bloques": _aliases_por_subcadena(request, ("BRCA1",))}]
                    return [{"valor": "12/05/2024", "bloques": _aliases_por_subcadena(request, ("12/05/2024",))}]

                url, result, requests = await self.execute(
                    mode, seleccion,
                    pdf_text=seguimiento if mode in ("pdf-texto", "texto-pdf") else completo,
                    note_text=CASO_BRCA1_Y_APC_VUS if mode in ("pdf-texto", "texto-pdf") else completo,
                    resolver=resolver,
                )
                try:
                    self.assertCountEqual([r["variable"]["id"] for r in requests], seleccion)
                    for request, chat in zip(requests, self.doble.chats, strict=True):
                        self.assertEqual(set(chat["format"]["properties"]), {"propuestas"})
                        self.assertEqual(set(request), {"variable", "paginas"})
                    por_id = {r["variable"]["id"]: r["variable"] for r in requests}
                    self.assertIn("VUS", por_id[GERMINAL]["criterios"]["clinical_scope"])
                    self.assertIn("VUS", por_id[GENES]["criterios"]["clinical_scope"])
                    self.assertIn("patogénica", por_id[GENES]["criterios"]["clinical_scope"].casefold())
                    for campo_id in (GERMINAL, GENES):
                        alcance = por_id[campo_id]["criterios"]["clinical_scope"].casefold()
                        self.assertIn("atribución dudosa", alcance)
                        self.assertIn("conflicto", alcance)
                        self.assertIn("episodio incierto", alcance)

                    campos = {field["id"]: field for field in result["fields"]}
                    for campo_id in seleccion:
                        self.assertIsNone(campos[campo_id]["value"])
                        self.assertEqual(campos[campo_id]["clinicalState"], "ambiguo_o_insuficiente")
                        self.assertEqual(campos[campo_id]["preparationState"], "pendiente")
                        sugerencia, = campos[campo_id]["suggestions"]
                        self.assertTrue(sugerencia["reviewRequired"])
                        self.assertTrue(sugerencia["sourceBlocks"])

                    self.assertEqual(campos[GERMINAL]["suggestions"][0]["displayValue"], "Sí")
                    self.assertEqual(campos[GENES]["suggestions"][0]["displayValue"], "BRCA1")
                    self.assertEqual(len(campos[GENES]["suggestions"]), 1)

                    otro = await self.nueva_sesion()
                    if mode != "pdf":
                        self.assertEqual((await self.client.get(url + "/text-blocks/T1", headers=otro)).status_code, 404)
                    if mode != "texto":
                        self.assertEqual((await self.client.get(url + "/documents/D1", headers=otro)).status_code, 404)

                    await self.confirm(url, GERMINAL, campos[GERMINAL]["suggestions"][0], 0)
                    confirmado = (await self.confirm(url, GENES, campos[GENES]["suggestions"][0], 1))["review"]
                    self.assertEqual(confirmado["reviewedSet"]["assignments"], [])
                    genes_rev = next(f for f in confirmado["fields"] if f["fieldId"] == GENES)
                    self.assertEqual(genes_rev["visibility"]["condition"]["state"], "cumplida")
                    opciones = confirmado["decisions"][-1]["value"]["options"]
                    self.assertEqual(opciones["13"], "si")
                    self.assertEqual(opciones["0"], "sin_determinar")
                    self.assertEqual({estado for codigo, estado in opciones.items() if codigo != "13"}, {"sin_determinar"})

                    corregido = await self.command(url, GERMINAL, 2, kind="correct", value={"kind": "code", "value": "0"})
                    self.assertIn(GENES, corregido["invalidatedFieldIds"])
                    genes_inv = next(f for f in corregido["review"]["fields"] if f["fieldId"] == GENES)
                    self.assertEqual(genes_inv["visibility"]["condition"]["state"], "incumplida")
                    self.assertIsNotNone(genes_inv["invalidation"])
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_vus_unica_y_variante_somatica_no_generan_propuesta_ni_negativo(self):
        for etiqueta, texto in (("vus_unica", CASO_VUS_UNICA), ("somatica", CASO_SOMATICA)):
            for mode in ("pdf", "texto"):
                with self.subTest(caso=etiqueta, mode=mode):
                    url, result, requests = await self.execute(
                        mode, (GERMINAL, GENES), pdf_text=texto, note_text=texto, resolver=lambda _r: [],
                    )
                    try:
                        por_id = {r["variable"]["id"]: r["variable"] for r in requests}
                        self.assertIn("somátic", por_id[GERMINAL]["criterios"]["clinical_scope"].casefold())
                        self.assertIn("somátic", por_id[GENES]["criterios"]["clinical_scope"].casefold())
                        self.assertIn("diferenci", por_id[GERMINAL]["criterios"]["clinical_scope"].casefold())
                        self.assertIn("diferenci", por_id[GENES]["criterios"]["clinical_scope"].casefold())
                        campos = {field["id"]: field for field in result["fields"]}
                        for campo_id in (GERMINAL, GENES):
                            self.assertIsNone(campos[campo_id]["value"])
                            self.assertEqual(campos[campo_id]["suggestions"], [])
                            self.assertEqual(campos[campo_id]["clinicalState"], "ambiguo_o_insuficiente")
                        self.assertTrue(all(op["state"] == "indeterminada" for op in campos[GENES]["options"]))
                        review = await self.get(url + "/review")
                        genes_rev = next(f for f in review["fields"] if f["fieldId"] == GENES)
                        self.assertEqual(genes_rev["visibility"]["condition"]["state"], "no_evaluable")
                        self.assertEqual(review["reviewedSet"]["assignments"], [])
                    finally:
                        await self.client.delete(url, headers=self.headers)

    async def test_dos_tumores_con_solo_colon_tratado_con_folfox_en_todas_las_modalidades(self):
        completo = f"{CASO_DOS_TUMORES_UN_FOLFOX_DIAGNOSTICO}\n{CASO_DOS_TUMORES_UN_FOLFOX_TRATAMIENTO}"
        seleccion = (EDAD, PRIMARIO, SEGUNDO_PRIMARIO)

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                def resolver(request):
                    vid = request["variable"]["id"]
                    if vid == EDAD:
                        return [{"valor": "62 años", "bloques": _aliases_por_subcadena(request, ("62 años", "FOLFOX"))}]
                    if vid == PRIMARIO:
                        return [{"valor": "Colon", "bloques": _aliases_por_subcadena(request, ("colon", "FOLFOX"))}]
                    return [{"valor": "mama", "bloques": _aliases_por_subcadena(request, ("Segundo tumor primario",))}]

                url, result, requests = await self.execute(
                    mode, seleccion,
                    pdf_text=CASO_DOS_TUMORES_UN_FOLFOX_DIAGNOSTICO if mode in ("pdf-texto", "texto-pdf") else completo,
                    note_text=CASO_DOS_TUMORES_UN_FOLFOX_TRATAMIENTO if mode in ("pdf-texto", "texto-pdf") else completo,
                    resolver=resolver,
                )
                try:
                    por_id = {r["variable"]["id"]: r["variable"] for r in requests}
                    for campo_id in (EDAD, PRIMARIO):
                        self.assertIn("fluoropirimidinas", (por_id[campo_id]["ambito_temporal"] or "").casefold())
                        self.assertIn("fluoropirimidinas", por_id[campo_id]["criterios"]["clinical_scope"].casefold())
                    self.assertIn("rangos ambiguos", por_id[EDAD]["criterios"]["clinical_scope"].casefold())
                    for campo_id in (EDAD, PRIMARIO, SEGUNDO_PRIMARIO):
                        alcance = por_id[campo_id]["criterios"]["clinical_scope"].casefold()
                        self.assertIn("atribución dudosa", alcance)
                        self.assertIn("conflicto", alcance)
                        self.assertIn("episodio incierto", alcance)
                    self.assertIn("segundo tumor primario", por_id[SEGUNDO_PRIMARIO]["criterios"]["clinical_scope"].casefold())
                    self.assertIn("metástasis", por_id[SEGUNDO_PRIMARIO]["criterios"]["clinical_scope"].casefold())

                    campos = {field["id"]: field for field in result["fields"]}
                    self.assertEqual(campos[EDAD]["suggestions"][0]["displayValue"], "62 años")
                    self.assertEqual(campos[PRIMARIO]["suggestions"][0]["displayValue"], "Colon")
                    self.assertEqual(campos[SEGUNDO_PRIMARIO]["suggestions"][0]["displayValue"], "mama")
                    if mode in ("pdf-texto", "texto-pdf"):
                        tipos = {bloque["kind"] for bloque in campos[EDAD]["suggestions"][0]["sourceBlocks"]}
                        self.assertEqual(tipos, {"pdf", "texto"})

                    await self.confirm(url, EDAD, campos[EDAD]["suggestions"][0], 0)
                    await self.confirm(url, PRIMARIO, campos[PRIMARIO]["suggestions"][0], 1)
                    confirmado = (await self.confirm(url, SEGUNDO_PRIMARIO, campos[SEGUNDO_PRIMARIO]["suggestions"][0], 2))["review"]
                    self.assertEqual(confirmado["reviewedSet"]["assignments"], [])
                    valores = {d["fieldId"]: d["value"] for d in confirmado["decisions"]}
                    self.assertEqual(valores[EDAD], {"kind": "text", "value": "62 años"})
                    self.assertEqual(valores[PRIMARIO], {"kind": "code", "value": "1"})
                    self.assertEqual(valores[SEGUNDO_PRIMARIO], {"kind": "code", "value": "2"})
                    await self.assert_blocked_destinations(url, confirmado["version"], mode)
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_segundo_primario_vs_metastasis_y_diferencia_o6_o7(self):
        # 1) Metástasis no acredita 339.
        url, result, _ = await self.execute(
            "pdf", (PRIMARIO, SEGUNDO_PRIMARIO), pdf_text=CASO_METASTASIS,
            resolver=lambda r: (
                [{"valor": "Colon", "bloques": _aliases_por_subcadena(r, ("colon",))}]
                if r["variable"]["id"] == PRIMARIO else []
            ),
        )
        try:
            campos = {field["id"]: field for field in result["fields"]}
            self.assertEqual(campos[PRIMARIO]["suggestions"][0]["displayValue"], "Colon")
            self.assertEqual(campos[SEGUNDO_PRIMARIO]["suggestions"], [])
        finally:
            await self.client.delete(url, headers=self.headers)

        # 2) O6 incluye Sarcoma (16) y O7 no incluye ni Sarcoma ni 777; un valor ajeno a O7 se descarta.
        sarcoma = "Informe del paciente: sarcoma primario tratado con FOLFOX; segundo tumor primario: sarcoma."
        url, result, requests = await self.execute(
            "texto", (PRIMARIO, SEGUNDO_PRIMARIO), pdf_text=sarcoma, note_text=sarcoma,
            resolver=lambda r: [{"valor": "Sarcoma", "bloques": ["1"]}],
        )
        try:
            formatos = {json.loads(chat["messages"][1]["content"])["variable"]["id"]: chat["format"]
                        for chat in self.doble.chats}
            enum_310 = formatos[PRIMARIO]["properties"]["propuestas"]["items"]["properties"]["valor"]["enum"]
            enum_339 = formatos[SEGUNDO_PRIMARIO]["properties"]["propuestas"]["items"]["properties"]["valor"]["enum"]
            self.assertIn("Sarcoma", enum_310)
            self.assertNotIn("Otros (especificar)", enum_310)
            self.assertEqual(enum_339, list(OPCIONES_O7.values()))
            self.assertNotIn("Sarcoma", enum_339)
            self.assertNotIn("Otros (especificar)", enum_339)

            campos = {field["id"]: field for field in result["fields"]}
            self.assertEqual(campos[PRIMARIO]["suggestions"][0]["value"], 16)
            self.assertEqual(campos[SEGUNDO_PRIMARIO]["suggestions"], [])
            self.assertEqual(campos[SEGUNDO_PRIMARIO]["editor"]["options"], OPCIONES_O7)
            self.assertNotIn("16", campos[SEGUNDO_PRIMARIO]["editor"]["options"])
            self.assertNotIn("777", campos[SEGUNDO_PRIMARIO]["editor"]["options"])
            self.assertIn(Codigo.CATEGORIA, {i["code"] for i in result["issues"]})
            rejected = await self.client.post(url + "/review/commands", headers=self.headers, json={
                "fieldId": SEGUNDO_PRIMARIO, "expectedVersion": 0, "kind": "confirm_suggestion",
                "suggestionOrigin": {"resultId": "C2", "mentionId": "M1"},
            })
            self.assertEqual(rejected.status_code, 422)
        finally:
            await self.client.delete(url, headers=self.headers)

    async def test_dos_tumores_ambos_tratados_con_fluoropirimidinas(self):
        # 308 conserva dos sugerencias por separado; 310 mantiene maxItems=1 y se abstiene sin elegir arbitrariamente.
        url, result, _ = await self.execute(
            "pdf", (EDAD, PRIMARIO), pdf_text=CASO_DOS_TUMORES_AMBOS_FP,
            resolver=lambda r: (
                [
                    {"valor": "58 años", "bloques": _aliases_por_subcadena(r, ("58 años",))},
                    {"valor": "64 años", "bloques": _aliases_por_subcadena(r, ("64 años",))},
                ] if r["variable"]["id"] == EDAD else []
            ),
        )
        try:
            formatos = {json.loads(chat["messages"][1]["content"])["variable"]["id"]: chat["format"]
                        for chat in self.doble.chats}
            self.assertNotIn("maxItems", formatos[EDAD]["properties"]["propuestas"])
            self.assertEqual(formatos[PRIMARIO]["properties"]["propuestas"]["maxItems"], 1)

            campos = {field["id"]: field for field in result["fields"]}
            sugerencias_edad = campos[EDAD]["suggestions"]
            self.assertEqual([s["displayValue"] for s in sugerencias_edad], ["58 años", "64 años"])
            self.assertEqual(len({s["sourceBlocks"][0]["bloque_id"] for s in sugerencias_edad}), 2)
            self.assertEqual(campos[PRIMARIO]["suggestions"], [])
            self.assertIsNone(campos[PRIMARIO]["value"])

            # En REV no pueden confirmarse dos valores distintos a la vez en el mismo campo escalar.
            ambas = await self.client.post(url + "/review/commands", headers=self.headers, json={
                "fieldId": EDAD, "expectedVersion": 0, "kind": "confirm_suggestion",
                "suggestionOrigins": [
                    {"resultId": s["resultId"], "mentionId": s["mentionId"]} for s in sugerencias_edad
                ],
            })
            self.assertEqual(ambas.status_code, 422)
        finally:
            await self.client.delete(url, headers=self.headers)

        # Si un modelo incumple maxItems=1 en 310, se rechaza el formato sin elegir arbitrariamente la primera.
        url, result, _ = await self.execute(
            "texto", (PRIMARIO,), pdf_text=CASO_DOS_TUMORES_AMBOS_FP, note_text=CASO_DOS_TUMORES_AMBOS_FP,
            resolver=lambda _r: [
                {"valor": "Colon", "bloques": ["1"]},
                {"valor": "Gástrico", "bloques": ["1"]},
            ],
        )
        try:
            campo, = result["fields"]
            self.assertEqual(campo["suggestions"], [])
            self.assertIsNone(campo["value"])
            self.assertIn(Codigo.FORMATO, {i["code"] for i in result["issues"]})
        finally:
            await self.client.delete(url, headers=self.headers)

    async def test_atribucion_familiar_referencias_invalidas_y_seleccion_parcial(self):
        # Atribución familiar no acredita 33/34.
        url, result, _ = await self.execute(
            "texto", (GERMINAL, GENES), pdf_text=CASO_FAMILIAR, note_text=CASO_FAMILIAR,
            resolver=lambda _r: [],
        )
        try:
            campos = {field["id"]: field for field in result["fields"]}
            self.assertEqual(campos[GERMINAL]["suggestions"], [])
            self.assertEqual(campos[GENES]["suggestions"], [])
        finally:
            await self.client.delete(url, headers=self.headers)

        # Selección parcial de 339 con bloque inexistente o duplicado: 1 llamada y pista descartada.
        texto_339 = "Informe del paciente: segundo tumor primario de mama."
        for bloques in (["99"], ["1", "1"]):
            with self.subTest(bloques=bloques):
                url, result, requests = await self.execute(
                    "texto", (SEGUNDO_PRIMARIO,), pdf_text=texto_339, note_text=texto_339,
                    resolver=lambda _r, b=bloques: [{"valor": "mama", "bloques": b}],
                )
                try:
                    self.assertEqual([r["variable"]["id"] for r in requests], [SEGUNDO_PRIMARIO])
                    campo, = result["fields"]
                    self.assertEqual(campo["suggestions"], [])
                    self.assertIn(Codigo.PISTA_REFERENCIA, {i["code"] for i in result["issues"]})
                    rejected = await self.client.post(url + "/review/commands", headers=self.headers, json={
                        "fieldId": SEGUNDO_PRIMARIO, "expectedVersion": 0, "kind": "confirm_suggestion",
                        "suggestionOrigin": {"resultId": "C1", "mentionId": "M1"},
                    })
                    self.assertEqual(rejected.status_code, 422)
                finally:
                    await self.client.delete(url, headers=self.headers)

        # Selección parcial de 34 sin 33: 1 llamada y R2 no_evaluable.
        url, result, requests = await self.execute(
            "pdf", (GENES,), pdf_text=CASO_BRCA1_Y_APC_VUS,
            resolver=lambda r: [{"valor": "BRCA1", "bloques": _aliases_por_subcadena(r, ("BRCA1",))}],
        )
        try:
            self.assertEqual([r["variable"]["id"] for r in requests], [GENES])
            campo, = result["fields"]
            sugerencia, = campo["suggestions"]
            review = (await self.confirm(url, GENES, sugerencia, 0))["review"]
            self.assertEqual(review["fields"][0]["visibility"]["condition"]["state"], "no_evaluable")
            self.assertEqual(review["reviewedSet"]["assignments"], [])
        finally:
            await self.client.delete(url, headers=self.headers)


if __name__ == "__main__":
    unittest.main()
