"""Contrato asistido multimodal con respuestas fijas, sin evaluación clínica."""
import asyncio
import json
import unittest
from pathlib import Path

from tests.fixtures.lote_101.casos import EDAD, FPGMX, GENES, GERMINAL, OPENLIS, POSITIVO, PRIMARIO, SEXO
from tests.test_cu04_texto import FIELD, TextoWebTest
from tests.test_cu04_upload import pdf_sintetico

CODES = "Código OpenLis: 00Ab-01/2. Código FPGMX: 00Ab-01/2."
DOC = "Informe del paciente. Último seguimiento de la primera línea de FOLFOX el 12/05/2024.\n" + "\n".join(
    dict.fromkeys(items[0][0] for key, items in POSITIVO.items() if key not in (OPENLIS, FPGMX))
)
NOTE = "😀 " + DOC + "\n" + CODES
PDF_ALIASES = {FIELD: "1", SEXO: "2", GERMINAL: "3", GENES: "3", EDAD: "4", PRIMARIO: "4",
               OPENLIS: "5", FPGMX: "5"}
ANSWERS = {key: items[0][1] for key, items in POSITIVO.items()} | {
    OPENLIS: "00Ab-01/2", FPGMX: "00Ab-01/2", FIELD: "12/05/2024",
}


class AsistidaV2Test(TextoWebTest):
    collection = True
    ollama_asistida = True
    upload_lots = Path(__file__).resolve().parents[1] / "config/lotes"

    async def execute(self, mode, fields, *, fixed=None):
        self.doble.chats.clear()

        def respond(payload):
            data = json.loads(payload["messages"][1]["content"])
            field = data["variable"]["id"]
            aliases = {
                "texto": ["1"], "pdf": [PDF_ALIASES[field]],
                "pdf-texto": ["1", "5"] if field == FIELD else ["5"],
                "texto-pdf": ["1", "2"] if field == FIELD else ["1"],
            }[mode]
            proposals = ([{"valor": ANSWERS[field], "bloques": aliases}]
                         if fixed is None else fixed[field])
            return {"done": True, "done_reason": "stop",
                    "message": {"content": json.dumps({"propuestas": proposals})}}

        self.doble.respuesta = respond
        selection = {"singlePatient": True, "fieldIds": list(fields)}
        pdf = ("files", ("sintetico.pdf", pdf_sintetico(DOC + ("\n" + CODES if mode == "pdf" else "")), "application/pdf"))
        note = ("text", (None, json.dumps(NOTE)))
        if mode == "texto":
            response = await self.start(text=NOTE, fieldIds=list(fields))
        elif mode == "pdf":
            response = await self.client.post("/api/executions/uploads", headers=self.headers,
                data={"selection": json.dumps(selection)}, files=[pdf])
        else:
            selection["schemaVersion"] = "1.2"
            sources = [pdf, note] if mode == "pdf-texto" else [note, pdf]
            response = await self.client.post("/api/executions/sources", headers=self.headers,
                files=[("selection", (None, json.dumps(selection))), *sources])
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        async with asyncio.timeout(10):
            while (state := await self.get(url))["state"] in ("recibida", "en_curso"):
                await asyncio.sleep(.01)
        self.assertIn(state["state"], ("completada", "completada_con_incidencias"), state)
        return url, await self.get(url + "/result")

    async def get(self, url):
        response = await self.client.get(url, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def command(self, url, field, version, **command):
        response = await self.client.post(url + "/review/commands", headers=self.headers, json={
            "fieldId": field, "expectedVersion": version, **command,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def confirm(self, url, field, suggestion, version):
        return await self.command(url, field, version, kind="confirm_suggestion", suggestionOrigin={
            key: suggestion[key] for key in ("resultId", "mentionId")
        })

    async def test_lote_y_variable_ordinaria_en_todas_las_modalidades(self):
        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                url, result = await self.execute(mode, ANSWERS)
                try:
                    requests = [json.loads(chat["messages"][1]["content"]) for chat in self.doble.chats]
                    self.assertCountEqual([request["variable"]["id"] for request in requests], ANSWERS.keys())
                    for request, chat in zip(requests, self.doble.chats, strict=True):
                        self.assertEqual(set(chat["format"]["properties"]), {"propuestas"})
                        self.assertEqual(set(request), {"variable", "paginas"})
                        self.assertEqual([pair[0] for group in request["paginas"] for pair in group["bloques"]],
                                         ["1"] if mode == "texto" else ["1", "2", "3", "4", "5"])
                    self.assertEqual(len(result["fields"]), len(ANSWERS))
                    if mode == "texto":
                        self.assertEqual(result["schemaVersion"], "1.3")
                        review = await self.get(url + "/review")
                        self.assertEqual(review["schemaVersion"], "1.3")
                        self.assertEqual(review["reviewedSet"]["base"]["preparationVersion"], "2.3")
                    suggestions = {}
                    for field in result["fields"]:
                        self.assertIsNone(field["value"])
                        self.assertEqual(field["evidence"], [])
                        clinical, = field["clinicalResults"]
                        self.assertEqual(clinical["mentions"], [])
                        self.assertEqual(clinical["state"], "ambiguo_o_insuficiente")
                        suggestion, = field["suggestions"]
                        suggestions[field["id"]] = suggestion
                        self.assertEqual(suggestion["displayValue"], ANSWERS[field["id"]])
                        self.assertTrue(suggestion["reviewRequired"])
                        self.assertEqual(suggestion["evidence"], [])
                        blocks = suggestion["sourceBlocks"]
                        if mode == "texto":
                            self.assertEqual(blocks, [{"kind": "texto", "bloque_id": "T1"}])
                        elif mode == "pdf":
                            self.assertEqual(blocks[0]["documento_id"], "D1")
                        elif field["id"] == FIELD:
                            self.assertEqual("-".join(block["kind"] for block in blocks), mode)
                        else:
                            self.assertEqual(blocks, [{"kind": "texto", "bloque_id": "T1"}])
                    other = await self.session()
                    if mode != "pdf":
                        original = url + "/text-blocks/T1"
                        self.assertEqual((await self.get(original))["text"], NOTE)
                        self.assertEqual((await self.client.get(original, headers=other)).status_code, 404)
                    if mode != "texto":
                        original_pdf = url + "/documents/D1"
                        self.assertEqual((await self.client.get(original_pdf, headers=other)).status_code, 404)
                    version = 0
                    for field in (GERMINAL, OPENLIS, FPGMX, EDAD, SEXO, GENES, PRIMARIO, FIELD):
                        confirmed = await self.confirm(url, field, suggestions[field], version)
                        review = confirmed["review"]
                        self.assertEqual(review["version"], version + 1)
                        self.assertEqual(review["reviewedSet"]["assignments"], [])
                        self.assertEqual(review["decisions"][-1]["suggestionOrigins"][0]["mentionId"],
                                         suggestions[field]["mentionId"])
                        version += 1
                    self.assertEqual(await self.get(url + "/result"), result)
                    if mode != "pdf":
                        for destination in ("csv", "redcap"):
                            denied = await self.client.post(url + f"/{destination}/preview", headers=self.headers)
                            self.assertEqual(denied.status_code, 409, denied.text)
                            self.assertEqual(denied.json()["detail"]["code"], "text_review_only")
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_dependencias_efectivas_despues_de_confirmar(self):
        for fields, invalidated, antecedent, value in (
            ((OPENLIS, FPGMX), FPGMX, OPENLIS, {"kind": "text", "value": "00Ab-01/3"}),
            ((GERMINAL, GENES), GENES, GERMINAL, {"kind": "code", "value": "0"}),
        ):
            with self.subTest(field=invalidated):
                url, result = await self.execute("texto", fields)
                try:
                    first, second = fields
                    suggestions = {f["id"]: f["suggestions"][0] for f in result["fields"]}
                    initial = await self.get(url + "/review")
                    self.assertEqual(initial["reviewedSet"]["assignments"], [])
                    await self.confirm(url, first, suggestions[first], 0)
                    review = (await self.confirm(url, second, suggestions[second], 1))["review"]
                    visible = next(f for f in review["fields"] if f["fieldId"] == invalidated)
                    if invalidated == FPGMX:
                        self.assertEqual(visible["validation"], "sin_valor")
                    else:
                        self.assertEqual(visible["visibility"]["condition"]["state"], "cumplida")
                        options = review["decisions"][-1]["value"]["options"]
                        self.assertEqual([code for code, state in options.items() if state == "si"], ["13"])
                        self.assertEqual({state for code, state in options.items() if code != "13"}, {"sin_determinar"})
                    corrected = await self.command(url, antecedent, 2, kind="correct", value=value)
                    self.assertIn(invalidated, corrected["invalidatedFieldIds"])
                    review = corrected["review"]
                    field = next(f for f in review["fields"] if f["fieldId"] == invalidated)
                    self.assertIsNotNone(field["invalidation"])
                    self.assertEqual(field["validation"], "sin_valor")
                    self.assertEqual(review["reviewedSet"]["assignments"], [])
                    if invalidated == FPGMX:
                        reviewed = (await self.confirm(url, FPGMX, suggestions[FPGMX], 3))["review"]
                        second = next(f for f in reviewed["fields"] if f["fieldId"] == FPGMX)
                        self.assertEqual(second["validation"], "validado")
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_seleccion_parcial_conserva_pistas_sin_resolver_antecedente(self):
        for selected in (FPGMX, GENES):
            with self.subTest(field=selected):
                url, result = await self.execute("texto", [selected])
                try:
                    self.assertEqual(len(self.doble.chats), 1)
                    field, = result["fields"]
                    self.assertEqual(field["id"], selected)
                    suggestion, = field["suggestions"]
                    self.assertIsNone(field["value"])
                    review = (await self.confirm(url, selected, suggestion, 0))["review"]
                    self.assertEqual(review["reviewedSet"]["assignments"], [])
                    if selected == GENES:
                        condition = review["fields"][0]["visibility"]["condition"]
                        self.assertEqual(condition["state"], "no_evaluable")
                    else:
                        self.assertEqual(review["fields"][0]["validation"], "sin_valor")
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_abstencion_o_alias_invalido_no_son_confirmables(self):
        for proposals in ([], [{"valor": "62 años", "bloques": ["99"]}],
                          [{"valor": "62 años", "bloques": ["1", "1"]}]):
            with self.subTest(proposals=proposals):
                url, result = await self.execute("texto", [EDAD], fixed={EDAD: proposals})
                try:
                    field, = result["fields"]
                    self.assertEqual(field["suggestions"], [])
                    self.assertEqual(field["clinicalState"], "ambiguo_o_insuficiente")
                    rejected = await self.client.post(url + "/review/commands", headers=self.headers, json={
                        "fieldId": EDAD, "expectedVersion": 0, "kind": "confirm_suggestion",
                        "suggestionOrigin": {"resultId": "C1", "mentionId": "M1"},
                    })
                    self.assertEqual(rejected.status_code, 422)
                finally:
                    await self.client.delete(url, headers=self.headers)


class ContratoAsistidoTextoTest(unittest.TestCase):
    def test_roundtrip_revalidacion_y_rechazo_de_localizadores_invalidos(self):
        from pydantic import ValidationError

        from src.cu04 import rcp
        from src.cu04.config import load_config
        from src.cu04.contracts import clinico, preparacion
        from src.cu04.contracts.integridad_documental import ErrorIntegridad
        from src.cu04.doc import leer_texto_pegado

        doc = leer_texto_pegado(NOTE, True)
        data = {
            "esquema": "CLI-001", "version_esquema": "1.4", "modalidad": "texto_pegado",
            "entrada_documental_id": doc.id, "resultados": [{
                "id": "C1", "variable_id": FIELD, "definicion_ref": "issue-17/seguimiento-primera-linea-explicito",
                "estado": "ambiguo_o_insuficiente", "motivo": "Cobertura no acreditada",
                "cobertura": {"bloques_evaluados": [], "bloques_parciales": [], "desenlace_busqueda": "interrumpida"},
                "pistas_revision": [{"id": "M1", "valor": ANSWERS[FIELD], "polaridad": "indeterminada",
                                     "sujeto": "no_determinado", "bloques": [{"bloque_id": "T1"}]}],
            }],
        }
        salida = clinico.desde_datos(data, doc)
        self.assertEqual(clinico.desde_json(clinico.a_json(salida), doc), salida)
        root = Path(__file__).resolve().parents[1]
        piloto = load_config(root / "tests/fixtures/onco_309_342_367.json")
        for config, version in ((piloto, "1.3"), (load_config(root / "config/lotes", piloto=piloto), "2.3")):
            selected = frozenset({FIELD})
            prepared, _ = rcp.preparar(doc, salida, config, field_ids=selected)
            self.assertEqual(prepared.version_esquema, version)
            self.assertEqual(rcp.verificar_preparacion(preparacion.a_json(prepared), doc, salida, config,
                                                      field_ids=selected), prepared)
            self.assertIsNone(prepared.campos[0].valor_preparado)
        pista = data["resultados"][0]["pistas_revision"][0]
        pista["bloques"] = [{"bloque_id": "T2"}]
        with self.assertRaises(ErrorIntegridad):
            clinico.desde_datos(data, doc)
        pista["bloques"] = [{"bloque_id": "T1", "inicio": 0, "fin": 1}]
        with self.assertRaises(ValidationError):
            clinico.desde_datos(data, doc)
        pista["bloques"] = [{"bloque_id": "T1"}]
        data["version_esquema"] = "1.2"
        with self.assertRaises(ValidationError):
            clinico.desde_datos(data, doc)
