"""Recorrido HTTP de la primera línea de QT con PDF sintético y Ollama doble."""

import asyncio
from contextlib import AsyncExitStack
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04.config import load_config
from src.cu04.csv_export import SyntheticFormat
from src.cu04.redcap import CreationPolicy, Destination, Metadata, RemoteField, RowContext
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.redcap_config import SyntheticRedcapConfig
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

ROOT = Path(__file__).resolve().parents[1]
LOT = ROOT / "config/lotes/102-primera-linea-qt.json"
CASES = json.loads((Path(__file__).parent / "fixtures/lote_102/quimioterapia.json").read_text(encoding="utf-8"))
TREATMENT = "tipo_de_tratamiento1"
PURPOSE = "porp_sito_de_la_quimiotera"
TOTAL = "lineas_de_quimioterapia_re"
SCHEME = "linea_qt_1"
CYCLES = "ciclos_qt_1"
START = "inicio_qt_linea_1"
PROGRESSION = "fecha_progresion_linea_1"
FOLLOWUP = "fecha_ultimo_seguimiento_l"
FIELDS = [PURPOSE, TOTAL, SCHEME, CYCLES, START, PROGRESSION]
PILOT = ["tipo_tumor1", TREATMENT, FOLLOWUP]
R3 = "[tipo_de_tratamiento1(2)] = '1'"
R4 = R3 + " and [lineas_de_quimioterapia_re] >= '1'"


class PerfilLotesWeb(unittest.IsolatedAsyncioTestCase):
    conjunto = False
    destination_field = TOTAL

    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        root = Path(stack.enter_context(TemporaryDirectory(prefix="cu04-102-")))
        settings = root / "settings"
        PreferenceFile(settings).save(Preferences(
            inference=InferencePreferences(mode="local", localModel="clinico:8b"),
            redcap=RedcapPreferences(),
        ))
        self.ollama = OllamaDoble()
        lots = LOT.parent
        if not self.conjunto:
            lots = root / "lotes"
            lots.mkdir()
            copyfile(LOT, lots / LOT.name)
        dictionary = load_config(lots, piloto=json.loads(load_fixtures()[CONFIG]))["dictionary_ref"]
        destination = Destination("redcap-sintetico", "lote-102-ficticio")
        metadata = Metadata(destination.project, "demo_id", False, (
            RemoteField("demo_id", "demo", "text"),
            RemoteField("demo_identity", "demo", "text"),
            RemoteField(self.destination_field, "demo", "text",
                        validation="number" if self.destination_field == TOTAL else None,
                        minimum="0" if self.destination_field == TOTAL else None),
        ))
        self.redcap_calls = []
        redcap = SyntheticRedcapConfig(
            destination, metadata, dictionary, (RowContext("SYN-102"),), self.redcap_transport,
            creation=CreationPolicy("demo_identity", r"PERSON-[A-Z0-9]+", r"NEW-[0-9]+",
                                    None, frozenset({self.destination_field})),
            authorize_creation=lambda *_: True,
        )
        csv = SyntheticFormat("lote-102-ficticio", ("actualizacion", "alta"), (("record", "demo_id"),),
                              tuple((field, field) for field in dict.fromkeys([*FIELDS, self.destination_field]) if field != PURPOSE),
                              tuple((PURPOSE, str(code), f"{PURPOSE}___{code}") for code in range(1, 5)))
        app = create_app(
            temp_root=root / "runs", settings_root=settings,
            ollama_transport=self.ollama, ollama_asistida=False, upload_lots=lots, redcap_config=redcap, csv_format=csv,
        )
        await stack.enter_async_context(app.router.lifespan_context(app))
        self.client = await stack.enter_async_context(AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
        ))
        response = await self.client.post("/api/session", headers={"X-CU04-Session": "new"})
        self.client.headers["Authorization"] = "Bearer " + response.json()["token"]

    def redcap_transport(self, *args):
        self.redcap_calls.append(args)
        raise AssertionError("El lote experimental no debe contactar con REDCap")

    async def ejecutar(self, fields, mentions, *, partial_for=(), relations=None, temporal_pending=()):
        def responder(payload):
            data = json.loads(payload["messages"][1]["content"])
            variable = data["variable"]["id"]
            self.assertTrue(data["variable"]["criterios"]["clinical_scope"])
            blocks = data["bloques"]
            findings = []
            for item in mentions:
                if item["field"] != variable:
                    continue
                block = next(b for b in blocks if item["quote"] in b["texto"])
                findings.append({
                    "id": f"M{len(findings) + 1}", "rol": item.get("role", "candidato"),
                    "sujeto": item.get("subject", "paciente"),
                    "polaridad": item.get("polarity", "afirmada"), "valor": item["value"],
                    "temporalidad": item.get("temporality"),
                    "evidencias": [{"referencia": block["referencia"],
                                    "fragmento": item.get("returned_quote", item["quote"]),
                                    "aporta": ["mencion"]}],
                })
            partial = variable in partial_for
            result = {
                "variable_id": variable, "desenlace_busqueda": "interrumpida" if partial else "terminada",
                "bloques_evaluados": [] if partial else [block["referencia"] for block in blocks],
                "bloques_parciales": [block["referencia"] for block in blocks] if partial else [],
                "menciones": findings, "relaciones": (relations or {}).get(variable, []),
                "seleccion_temporal_pendiente": variable in temporal_pending,
            }
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(result)}}

        self.ollama.respuesta = responder
        source = "\n".join(dict.fromkeys(item["quote"] for item in mentions))
        response = await self.client.post(
            "/api/executions/uploads",
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": fields})},
            files={"files": ("sintetico-102.pdf", pdf_sintetico(source), "application/pdf")},
        )
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        for _ in range(300):
            status = (await self.client.get(url)).json()
            if status["state"] not in ("en_curso", "recibida"):
                return url, status
            await asyncio.sleep(.01)
        self.fail("La ejecución sintética no terminó")

    async def resultado(self, url):
        response = await self.client.get(url + "/result")
        self.assertEqual(response.status_code, 200, response.text)
        return {field["id"]: field for field in response.json()["fields"]}

    async def revisar(self, url, field, version, kind, value=None, *, expected_code=200):
        command = {"expectedVersion": version, "fieldId": field, "kind": kind}
        if value is not None:
            command["value"] = value
        response = await self.client.post(url + "/review/commands", json=command)
        self.assertEqual(response.status_code, expected_code, response.text)
        return response.json()

    async def comprobar_bloqueo(self, url, version):
        for route, reason in (("redcap", "redcap_incompatible_review"), ("csv", "csv_experimental")):
            status = (await self.client.get(url + f"/{route}")).json()
            self.assertFalse(status["available"])
            self.assertEqual(status["reason"], reason)
            for operation, context in (
                ("actualizacion", {"record": "SYN-102"}),
                ("alta", {"record": "NEW-102", **({"identity": "PERSON-102"} if route == "redcap" else {})}),
            ):
                response = await self.client.post(url + f"/{route}/preview", json={
                    "expectedVersion": version, "operation": operation, "context": context,
                    "identityConfirmed": True,
                })
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["detail"]["code"], reason)
        response = await self.client.post(url + "/csv/download", json={"previewId": "A" * 32})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "csv_experimental")
        self.assertEqual(self.redcap_calls, [])


class PrimeraLineaQTTest(PerfilLotesWeb):
    async def test_recorrido_positivo_con_citas_y_texto_revisable(self):
        catalog = (await self.client.get("/api/presentation")).json()
        self.assertEqual(catalog["fieldIds"], PILOT)
        self.assertEqual(catalog["uploadFieldIds"], PILOT + FIELDS + ["dosis"])
        url, status = await self.ejecutar([TREATMENT, *FIELDS], CASES["positivo"])
        self.assertIn(status["state"], ("completada", "completada_con_incidencias"), status)
        results = await self.resultado(url)
        self.assertEqual(list(results), [TREATMENT, *FIELDS])
        self.assertEqual([results[field]["value"] for field in FIELDS],
                         [[2], 1, "esquema Alfa", "6", "12/05/2024", "20/10/2024"])
        self.assertEqual({option["code"]: option["state"] for option in results[PURPOSE]["options"]},
                         {"1": "indeterminada", "2": "marcada", "3": "indeterminada", "4": "indeterminada"})
        for item in CASES["positivo"][1:]:
            with self.subTest(field=item["field"]):
                field = results[item["field"]]
                self.assertEqual(field["clinicalState"], "respaldado")
                quote, = field["evidence"]
                self.assertEqual((quote["archivo"], quote["documento_id"], quote["pagina"], quote["fragmento"]),
                                 ("sintetico-102.pdf", "D1", 1, item["quote"]))
                self.assertTrue(quote["bloque_id"])
                if item["field"] in (SCHEME, CYCLES):
                    self.assertEqual(field["displayValue"], item["value"])
                    self.assertEqual(field["preparationState"], "pendiente")
                    self.assertEqual(field["incorporationState"], "pendiente")
                    self.assertIsNone(field["editor"]["maxLength"])
                    mention, = field["clinicalResults"][0]["mentions"]
                    self.assertEqual(mention["value"], {"kind": "text", "value": item["value"]})
        self.assertEqual((await self.client.get(url + "/documents/D1")).status_code, 200)

    async def test_correcciones_con_citas_y_reevaluacion_de_r4(self):
        url, _ = await self.ejecutar([TREATMENT, *FIELDS, FOLLOWUP], [*CASES["positivo"], CASES["seguimiento"]])
        initial = (await self.client.get(url + "/review")).json()
        fields = {field["fieldId"]: field for field in initial["fields"]}
        self.assertEqual(initial["reviewedSet"]["base"]["preparationVersion"], "2.0")
        for field in FIELDS:
            condition = fields[field]["visibility"]["condition"]
            rule, expression = ("R3", R3) if field in (PURPOSE, TOTAL) else ("R4", R4)
            self.assertEqual((condition["ruleRef"], condition["expression"], condition["state"]),
                             (rule, expression, "cumplida"))
        await self.comprobar_bloqueo(url, 0)

        automatic = await self.resultado(url)
        for index, (field, text) in enumerate(((SCHEME, "esquema Alfa (nota del revisor)"), (CYCLES, "6 ciclos"))):
            version = index * 2
            result, = automatic[field]["clinicalResults"]
            mention, = result["mentions"]
            original = {"kind": "text", "value": automatic[field]["value"]}
            origins = [{"resultId": result["resultId"], "mentionId": mention["mentionId"]}]

            response = await self.revisar(url, field, version, "accept")
            decision = next(item for item in response["review"]["decisions"] if item["fieldId"] == field)
            self.assertEqual(decision["kind"], "accept")
            self.assertEqual(decision["value"], original)
            self.assertEqual(decision["originalValue"], original)
            self.assertEqual(decision["originalOrigins"], origins)
            self.assertEqual(response["review"]["reviewedSet"]["assignments"], [])

            correction = {"kind": "text", "value": text}
            response = await self.revisar(url, field, version + 1, "correct", correction)
            decision = next(item for item in response["review"]["decisions"] if item["fieldId"] == field)
            self.assertEqual(decision["value"], correction)
            self.assertEqual(decision["source"], "humana")
            self.assertEqual(decision["originalValue"], original)
            self.assertEqual(decision["originalOrigins"], origins)
            self.assertEqual(response["review"]["reviewedSet"]["assignments"], [])
        self.assertEqual(await self.resultado(url), automatic)

        await self.revisar(url, START, 4, "correct", {"kind": "date_dmy", "value": "31/02/2024"}, expected_code=422)
        await self.revisar(url, START, 4, "accept")
        response = await self.revisar(url, FOLLOWUP, 5, "accept")
        self.assertEqual(response["review"]["reviewedSet"]["assignments"], [])
        await self.comprobar_bloqueo(url, 6)
        response = await self.revisar(url, TOTAL, 6, "correct", {"kind": "number", "value": "0"})
        self.assertEqual(set(response["invalidatedFieldIds"]), {SCHEME, CYCLES, START})
        snapshot = response["review"]
        fields = {field["fieldId"]: field for field in snapshot["fields"]}
        for field in (SCHEME, CYCLES, START, PROGRESSION):
            self.assertEqual(fields[field]["visibility"]["condition"]["state"], "incumplida")
        self.assertEqual(fields[SCHEME]["invalidation"]["causedByFieldId"], TOTAL)
        self.assertEqual(fields[SCHEME]["invalidation"]["previousDecision"]["displayValue"],
                         "esquema Alfa (nota del revisor)")
        self.assertIsNone(fields[PROGRESSION]["invalidation"])
        self.assertEqual(fields[FOLLOWUP]["state"], "accepted")
        self.assertEqual(fields[FOLLOWUP]["visibility"]["state"], "sin_condicion")
        self.assertEqual(snapshot["reviewedSet"]["assignments"], [])
        self.assertEqual(await self.resultado(url), automatic)
        await self.comprobar_bloqueo(url, 7)

        response = await self.revisar(url, TOTAL, 7, "undo")
        fields = {field["fieldId"]: field for field in response["review"]["fields"]}
        self.assertEqual(fields[START]["visibility"]["condition"]["state"], "cumplida")
        self.assertEqual(fields[START]["invalidation"]["causedByFieldId"], TOTAL)

    async def test_opciones_multiples_con_sus_citas_y_solo_variables_solicitadas(self):
        url, _ = await self.ejecutar([PURPOSE], CASES["propósitos"])
        self.assertEqual(len(self.ollama.chats), 1)
        results = await self.resultado(url)
        self.assertEqual(list(results), [PURPOSE])
        self.assertEqual(results[PURPOSE]["value"], [1, 3, 4])
        self.assertEqual({option["code"]: option["state"] for option in results[PURPOSE]["options"]},
                         {"1": "marcada", "2": "indeterminada", "3": "marcada", "4": "marcada"})
        self.assertEqual([item["evidence"][0]["fragmento"]
                          for item in results[PURPOSE]["clinicalResults"][0]["mentions"]],
                         [item["quote"] for item in CASES["propósitos"]])
        review = (await self.client.get(url + "/review")).json()
        condition = review["fields"][0]["visibility"]["condition"]
        self.assertEqual(condition["state"], "no_evaluable")
        self.assertIsNone(condition["operands"][0]["value"])

    async def test_ausencia_de_total_y_visibilidad_trivaluada(self):
        treatment = CASES["positivo"][0]
        for label, item, selection, expected_r3, expected_r4 in (
            ("confirmada", treatment, [TREATMENT, TOTAL, START, SCHEME], "cumplida", "no_evaluable"),
            ("negación explícita", {**treatment, "quote": "No recibió quimioterapia.", "polarity": "negada"},
             [TREATMENT, TOTAL, START, SCHEME], "incumplida", "incumplida"),
            ("solo cirugía", {**treatment, "quote": "Recibió cirugía.", "value": "Cirugía"},
             [TREATMENT, TOTAL, START, SCHEME], "no_evaluable", "no_evaluable"),
            ("total no seleccionado", treatment, [TREATMENT, START, SCHEME], None, "no_evaluable"),
        ):
            with self.subTest(case=label):
                mentions = [item, *(entry for entry in CASES["positivo"] if entry["field"] in (START, SCHEME))]
                if TOTAL not in selection:
                    mentions.append(CASES["positivo"][2])
                url, _ = await self.ejecutar(selection, mentions)
                results = await self.resultado(url)
                self.assertEqual(set(results), set(selection))
                if TOTAL in selection:
                    self.assertIsNone(results[TOTAL]["value"])
                    self.assertEqual(results[TOTAL]["clinicalState"], "no_encontrado")
                self.assertEqual(results[START]["value"], "12/05/2024")
                self.assertEqual(results[SCHEME]["clinicalResults"][0]["mentions"][0]["value"]["value"], "esquema Alfa")
                review = (await self.client.get(url + "/review")).json()
                visible = {field["fieldId"]: field["visibility"]["condition"] for field in review["fields"]}
                if TOTAL in selection:
                    self.assertEqual(visible[TOTAL]["state"], expected_r3)
                for field in (START, SCHEME):
                    self.assertEqual(visible[field]["state"], expected_r4)
                    self.assertIsNone(visible[field]["operands"][1]["value"])
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_planes_prescripciones_y_fechas_sin_vinculo_quedan_como_contexto(self):
        url, _ = await self.ejecutar(FIELDS, CASES["contexto"])
        results = await self.resultado(url)
        for field in results.values():
            with self.subTest(field=field["id"]):
                self.assertIsNone(field["value"])
                references = [mention["role"] for mention in field["clinicalResults"][0]["mentions"]]
                self.assertTrue(references)
                self.assertEqual(set(references), {"contextual"})
        self.assertEqual({option["state"] for option in results[PURPOSE]["options"]}, {"indeterminada"})

    async def test_cobertura_parcial_conserva_afirmaciones_locales_y_deja_el_total_pendiente(self):
        url, _ = await self.ejecutar([TREATMENT, *FIELDS], CASES["positivo"], partial_for=FIELDS)
        results = await self.resultado(url)
        for field in FIELDS:
            with self.subTest(field=field):
                expected = "ambiguo_o_insuficiente" if field == TOTAL else "respaldado"
                self.assertEqual(results[field]["clinicalState"], expected)
                clinical, = results[field]["clinicalResults"]
                self.assertEqual(clinical["coverage"]["outcome"], "interrumpida")
                self.assertIn("Búsqueda interrumpida", clinical["reason"])
                self.assertTrue(clinical["mentions"][0]["evidence"])
        self.assertIsNone(results[TOTAL]["value"])
        self.assertEqual(results[TOTAL]["clinicalResults"][0]["mentions"][0]["value"],
                         {"kind": "number", "value": "1"})
        self.assertEqual(results[START]["value"], "12/05/2024")
        review = (await self.client.get(url + "/review")).json()
        fields = {field["fieldId"]: field for field in review["fields"]}
        self.assertEqual(fields[START]["visibility"]["condition"]["state"], "no_evaluable")

    async def test_total_numerico_entero_no_negativo_y_cero_explicito(self):
        for value, expected in ((-1, None), (1.5, None), (0, 0), (12, 12)):
            with self.subTest(value=value):
                mention = {"field": TOTAL, "quote": f"Total de líneas recibidas: {value}.", "value": value}
                url, _ = await self.ejecutar([TOTAL], [mention])
                result = (await self.resultado(url))[TOTAL]
                self.assertEqual(result["value"], expected)
                self.assertEqual(result["preparationState"], "incompatible" if expected is None else "validado")
                self.assertEqual((result["editor"]["kind"], result["editor"]["minimum"], result["editor"]["precision"]),
                                 ("number", "0", 0))
                self.assertIsNone(result["editor"]["maximum"])
                for invalid in ("-1", "1.5"):
                    await self.revisar(url, TOTAL, 0, "correct", {"kind": "number", "value": invalid}, expected_code=422)
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_discrepancia_sujeto_sospecha_y_fechas_incompatibles(self):
        mentions = [
            {"field": TOTAL, "quote": "Total de líneas recibidas: 1.", "value": 1},
            {"field": TOTAL, "quote": "Total de líneas recibidas: 2.", "value": 2},
            {"field": SCHEME, "quote": "Su hermana recibió el esquema Beta en primera línea.", "value": "esquema Beta",
             "subject": "familiar", "role": "contextual"},
            {"field": PROGRESSION, "quote": "Sospecha de progresión de primera línea el 20/10/2024.",
             "value": "20/10/2024", "polarity": "sospechada", "role": "contextual"},
            {"field": START, "quote": "Inicio efectivo de primera línea el 31/02/2024.", "value": "31/02/2024"},
        ]
        url, _ = await self.ejecutar([TOTAL, SCHEME, START, PROGRESSION], mentions, relations={
            TOTAL: [{"primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion"}],
        })
        results = await self.resultado(url)
        self.assertTrue(all(result["value"] is None for result in results.values()))
        self.assertEqual(results[TOTAL]["clinicalState"], "contradictorio")
        clinical, = results[TOTAL]["clinicalResults"]
        self.assertEqual([item["value"]["value"] for item in clinical["mentions"]], ["1", "2"])
        self.assertEqual(clinical["relations"][0]["kind"], "contradiccion")
        self.assertEqual(results[START]["preparationState"], "incompatible")
        self.assertEqual(results[SCHEME]["clinicalResults"][0]["mentions"][0]["subject"], "familiar")
        self.assertEqual(results[PROGRESSION]["clinicalResults"][0]["mentions"][0]["polarity"], "sospechada")

    async def test_fecha_parcial_y_episodio_incierto(self):
        mentions = [
            {"field": START, "quote": "Inicio efectivo en mayo de 2024.", "value": "mayo de 2024", "role": "contextual"},
            {"field": PROGRESSION, "quote": "En 2024 consta progresión de primera línea el 20/10/2024.",
             "value": "20/10/2024"},
            {"field": PROGRESSION, "quote": "En 2025 consta progresión de primera línea el 21/10/2025.",
             "value": "21/10/2025"},
        ]
        url, _ = await self.ejecutar([START, PROGRESSION], mentions, temporal_pending=(PROGRESSION,), relations={
            PROGRESSION: [{"primera_id": "M1", "segunda_id": "M2", "tipo": "incierta"}],
        })
        results = await self.resultado(url)
        self.assertIsNone(results[START]["value"])
        self.assertIsNone(results[PROGRESSION]["value"])
        clinical, = results[PROGRESSION]["clinicalResults"]
        self.assertTrue(clinical["temporalSelectionPending"])
        self.assertEqual(clinical["relations"][0]["kind"], "incierta")
        self.assertEqual(len(clinical["mentions"]), 2)

    async def test_repeticion_documentada_se_conserva_sin_inferir_otro_total(self):
        mention = CASES["positivo"][3]
        duplicate = {**mention, "quote": "Se reproduce el mismo episodio: primera línea administrada, esquema Alfa."}
        url, _ = await self.ejecutar([TOTAL, SCHEME], [mention, duplicate], relations={
            SCHEME: [{"primera_id": "M1", "segunda_id": "M2", "tipo": "mismo_hecho"}],
        })
        results = await self.resultado(url)
        self.assertIsNone(results[TOTAL]["value"])
        clinical, = results[SCHEME]["clinicalResults"]
        self.assertEqual(clinical["relations"][0]["kind"], "mismo_hecho")
        self.assertEqual([mention["evidence"][0]["fragmento"] for mention in clinical["mentions"]],
                         [mention["quote"], duplicate["quote"]])

    async def test_seguimiento_367_con_y_sin_vinculo_mantiene_su_propio_criterio(self):
        for key, value in (("seguimiento", "12/05/2024"), ("consulta", None)):
            with self.subTest(case=key):
                url, _ = await self.ejecutar([FOLLOWUP, TOTAL], [CASES[key]])
                results = await self.resultado(url)
                self.assertEqual(results[FOLLOWUP]["value"], value)
                self.assertEqual(results[FOLLOWUP]["evidence"][0]["fragmento"], CASES[key]["quote"])
                self.assertIsNone(results[FOLLOWUP]["visibility"])
                self.assertIsNone(results[TOTAL]["value"])
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_rechaza_cita_inventada(self):
        url, status = await self.ejecutar([START], [
            {**CASES["positivo"][5], "returned_quote": "Cita ajena al PDF."},
        ])
        self.assertEqual(status["state"], "completada_con_incidencias")
        payload = (await self.client.get(url + "/result")).json()
        field, = payload["fields"]
        self.assertEqual(field["clinicalState"], "ambiguo_o_insuficiente")
        self.assertIsNone(field["value"])
        self.assertEqual(field["evidence"], [])
        self.assertIn("cita_no_literal", {issue["code"] for issue in payload["issues"]})
        self.assertEqual((await self.client.get(url + "/review")).status_code, 200)


class LotesClinicosConjuntosTest(PerfilLotesWeb):
    conjunto = True

    grupos_r = (
        (PURPOSE, TOTAL),
        (SCHEME, CYCLES, START, PROGRESSION),
        ("linea_qt_2", "ciclos_qt_2", "inicio_qt_linea_2", "fecha_progresion_linea_2", "fecha_ultimo_seguimiento_l_2"),
        ("linea_qt_3", "ciclos_qt_3", "inicio_qt_linea_3", "fecha_progresion_linea_3", "fecha_ultimo_seguimiento_l_3"),
    )
    campos_104 = ("quimioterapia_completada", "motivo_fin_quimioterapia", "evolucion_cancer")

    async def test_catalogo_conjunto_y_definicion_unica_de_362(self):
        catalog = (await self.client.get("/api/presentation")).json()
        self.assertEqual(catalog["fieldIds"], PILOT)
        expected = {*PILOT, *self.campos_104, *(field for group in self.grupos_r for field in group)}
        upload_ids = catalog["uploadFieldIds"]
        missing = expected.difference(upload_ids)
        self.assertFalse(missing, f"Campos requeridos ausentes: {sorted(missing)}")
        self.assertEqual(len(upload_ids), len(set(upload_ids)), "Identificadores duplicados en el catálogo")
        configured = {
            field["id"]
            for path in LOT.parent.glob("*.json")
            for field in json.loads(path.read_text(encoding="utf-8"))["fields"]
        }
        self.assertSetEqual(set(upload_ids), set(PILOT) | configured)
        self.assertEqual(upload_ids.count(TOTAL), 1)
        url, _ = await self.ejecutar([TOTAL], [CASES["positivo"][2]])
        result = (await self.resultado(url))[TOTAL]
        self.assertEqual(result["value"], 1)
        self.assertEqual((result["editor"]["kind"], result["editor"]["minimum"], result["editor"]["precision"]),
                         ("number", "0", 0))
        self.assertIsNone(result["editor"]["maximum"])
        definition, = result["clinicalResults"]
        self.assertEqual(definition["variableId"], TOTAL)
        self.assertEqual(definition["definitionRef"], "cu04/102/v1/362/definicion")

    async def test_matriz_r3_a_r6_con_el_total_real_del_lote_102(self):
        affirmed = CASES["positivo"][0]
        denied = {**affirmed, "quote": "No recibió quimioterapia.", "polarity": "negada"}
        unknown = {**affirmed, "quote": "Recibió cirugía.", "value": "Cirugía"}
        yes, no, pending = "cumplida", "incumplida", "no_evaluable"
        selected = [TREATMENT, *(field for group in self.grupos_r for field in group)]
        for treatment, total, omit, states in (
            (affirmed, 0, None, (yes, no, no, no)),
            (affirmed, 1, None, (yes, yes, no, no)),
            (affirmed, 2, None, (yes, yes, yes, no)),
            (affirmed, 3, None, (yes, yes, yes, yes)),
            (affirmed, None, None, (yes, pending, pending, pending)),
            (affirmed, 3, TOTAL, (yes, pending, pending, pending)),
            (affirmed, 3, TREATMENT, (pending, pending, pending, pending)),
            (unknown, None, None, (pending, pending, pending, pending)),
            (unknown, 3, None, (pending, pending, pending, pending)),
            (unknown, 0, None, (pending, no, no, no)),
            (denied, None, None, (no, no, no, no)),
            (denied, 3, None, (no, no, no, no)),
        ):
            with self.subTest(treatment=treatment["quote"], total=total, omit=omit):
                mentions = [treatment]
                if total is not None:
                    mentions.append({"field": TOTAL, "quote": f"Total de líneas recibidas: {total}.", "value": total})
                selection = [field for field in selected if field != omit]
                url, _ = await self.ejecutar(selection, mentions)
                results = await self.resultado(url)
                self.assertCountEqual(results, selection)
                if TOTAL in results:
                    self.assertEqual(results[TOTAL]["value"], total)
                snapshot = (await self.client.get(url + "/review")).json()
                fields = {item["fieldId"]: item for item in snapshot["fields"]}
                for group, expected in zip(self.grupos_r, states, strict=True):
                    for field in group:
                        if field != omit:
                            self.assertEqual(fields[field]["visibility"]["condition"]["state"], expected, field)
                self.assertEqual(snapshot["reviewedSet"]["assignments"], [])
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_correccion_de_362_revisa_las_tres_lineas_y_coexiste_con_367_y_104(self):
        second, third = "linea_qt_2", "inicio_qt_linea_3"
        completion, reason, evolution = self.campos_104
        positive = [
            {**item, "quote": "Total de líneas recibidas: 3.", "value": 3} if item["field"] == TOTAL else item
            for item in CASES["positivo"]
        ]
        mentions = [*positive, CASES["seguimiento"], *CASES["coexistencia"]]
        selected = [TREATMENT, *FIELDS, second, third, FOLLOWUP, *self.campos_104]
        url, _ = await self.ejecutar(selected, mentions)
        results = await self.resultado(url)
        self.assertEqual([results[field]["value"] for field in (TOTAL, SCHEME, second, third, FOLLOWUP, *self.campos_104)],
                         [3, "esquema Alfa", "esquema Beta", "10/04/2025", "12/05/2024", 0, 1, [2]])
        for item in CASES["coexistencia"]:
            self.assertEqual(results[item["field"]]["evidence"][0]["fragmento"], item["quote"])
        self.assertIsNone(results[FOLLOWUP]["visibility"])
        self.assertEqual(results[FOLLOWUP]["evidence"][0]["fragmento"], CASES["seguimiento"]["quote"])

        initial = (await self.client.get(url + "/review")).json()
        fields = {item["fieldId"]: item for item in initial["fields"]}
        for field in (SCHEME, second, third):
            condition = fields[field]["visibility"]["condition"]
            self.assertEqual(condition["state"], "cumplida")
            self.assertEqual(condition["operands"][1]["value"], "3")
            self.assertEqual(condition["operands"][1]["source"], "automatica")

        reviewed = (SCHEME, second, third, FOLLOWUP, completion, reason, evolution)
        for version, field in enumerate(reviewed):
            await self.revisar(url, field, version, "accept")
        version = len(reviewed)
        for total, expected, invalidated in (
            ("0", ("incumplida", "incumplida", "incumplida"), {SCHEME, second, third}),
            ("2", ("cumplida", "cumplida", "incumplida"), set()),
            ("3", ("cumplida", "cumplida", "cumplida"), set()),
        ):
            response = await self.revisar(url, TOTAL, version, "correct", {"kind": "number", "value": total})
            version += 1
            self.assertEqual(set(response["invalidatedFieldIds"]), invalidated)
            snapshot = response["review"]
            fields = {item["fieldId"]: item for item in snapshot["fields"]}
            for field, state in zip((SCHEME, second, third), expected, strict=True):
                entry = fields[field]
                condition = entry["visibility"]["condition"]
                self.assertEqual(condition["state"], state)
                self.assertEqual(condition["operands"][1]["value"], total)
                self.assertEqual(condition["operands"][1]["source"], "humana")
                self.assertEqual(entry["state"], "pending")
                invalidation = entry["invalidation"]
                self.assertEqual(invalidation["causedByFieldId"], TOTAL)
                self.assertEqual(invalidation["previousDecision"]["displayValue"], results[field]["displayValue"])
            for field in (FOLLOWUP, *self.campos_104):
                self.assertIsNone(fields[field]["invalidation"])
                self.assertEqual(fields[field]["state"], "accepted")
            self.assertEqual(fields[FOLLOWUP]["visibility"]["state"], "sin_condicion")
            self.assertEqual(fields[reason]["visibility"]["condition"]["state"], "cumplida")
            self.assertEqual(snapshot["reviewedSet"]["assignments"], [])
        self.assertEqual(await self.resultado(url), results)
        await self.comprobar_bloqueo(url, version)
