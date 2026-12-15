"""Recorrido HTTP de finalización y evolución con PDF y respuesta LLM sintéticos."""

import asyncio
from dataclasses import replace
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04.config import load_config
from src.cu04.csv_export import SyntheticFormat
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests import redcap_synthetic_server as redcap
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

FIXTURES = Path(__file__).parent / "fixtures" / "lote_104"
LOTES = Path(__file__).resolve().parents[1] / "config" / "lotes"
LOTE = LOTES / "104-finalizacion-evolucion.json"
FIN = "quimioterapia_completada"
MOTIVO = "motivo_fin_quimioterapia"
EVOLUCION = "evolucion_cancer"
CAMPOS = (FIN, MOTIVO, EVOLUCION)
OPCIONES = {FIN: ["Sí", "No"], MOTIVO: ["Exitus", "Toxicidad"], EVOLUCION: ["Recidiva", "Progresión"]}


class CargaLote104Test(unittest.TestCase):
    def test_directorio_comun_incluye_las_tres_filas(self):
        piloto = json.loads(load_fixtures()[CONFIG])
        diccionario = load_config(LOTES, piloto=piloto)
        campos = {campo["id"] for campo in diccionario["fields"]}
        self.assertTrue(set(CAMPOS) <= campos, f"Campos del lote ausentes: {set(CAMPOS) - campos}")


class DestinoSintetico(redcap.RedcapTransport):
    def __call__(self, destination, form):
        respuesta = super().__call__(destination, form)
        if form["content"] == "metadata":
            respuesta.extend((
                {"field_name": FIN, "form_name": "demo", "field_type": "yesno"},
                {"field_name": MOTIVO, "form_name": "demo", "field_type": "dropdown",
                 "select_choices_or_calculations": "0, Exitus | 1, Toxicidad"},
                {"field_name": EVOLUCION, "form_name": "demo", "field_type": "checkbox",
                 "select_choices_or_calculations": "1, Recidiva | 2, Progresión"},
            ))
        return respuesta


class LoteFinalizacionEvolucionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        root = Path(temporal.name)
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel="clinico:8b"),
            redcap=RedcapPreferences(),
        ))
        self.ollama = OllamaDoble()
        self.redcap = DestinoSintetico()
        piloto = json.loads(load_fixtures()[CONFIG])
        lotes_aislados = root / "lotes"
        lotes_aislados.mkdir()
        copyfile(LOTE, lotes_aislados / LOTE.name)
        diccionario = load_config(lotes_aislados, piloto=piloto)
        destino = replace(redcap.config(self.redcap, enable_creation=True),
                          dictionary_ref=diccionario["dictionary_ref"])
        csv = SyntheticFormat("ficticio", ("alta", "actualizacion"), (("record", "demo_id"),),
                              ((FIN, FIN), (MOTIVO, MOTIVO)),
                              ((EVOLUCION, "1", EVOLUCION + "___1"), (EVOLUCION, "2", EVOLUCION + "___2")))
        app = create_app(temp_root=root / "runs", settings_root=root / "settings",
                         upload_lots=lotes_aislados, ollama_transport=self.ollama, ollama_asistida=False,
                         csv_format=csv, redcap_config=destino)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url=HOST))
        sesion = await self.client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
        self.client.headers.update({"Origin": HOST, "Authorization": "Bearer " + sesion.json()["token"]})

    async def cargar(self, caso, campos):
        response = await self.client.post(
            "/api/executions/uploads",
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": list(campos)})},
            files={"files": ("sintetico-104.pdf", pdf_sintetico("\n".join(caso["texto"])), "application/pdf")},
        )
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        for _ in range(300):
            estado = (await self.client.get(url)).json()
            if estado["state"] not in ("en_curso", "recibida"):
                return url, estado
            await asyncio.sleep(.01)
        self.fail("La ejecución sintética no terminó")

    async def ejecutar(self, caso, campos=CAMPOS):
        self.ollama.respuesta = lambda payload: respuesta_llm(payload, caso)
        url, estado = await self.cargar(caso, campos)
        self.assertIn(estado["state"], ("completada", "completada_con_incidencias"), estado)
        resultado = (await self.client.get(url + "/result")).json()
        self.assertEqual([campo["id"] for campo in resultado["fields"]], list(campos))
        return url, resultado["fields"]

    async def test_caso_issue_104(self):
        catalogo = (await self.client.get("/api/presentation")).json()
        self.assertEqual(catalogo["uploadFieldIds"], catalogo["fieldIds"] + list(CAMPOS))
        url, (fin, motivo, evolucion) = await self.ejecutar(CASOS["toxicidad"])
        self.assertEqual([fin["value"], motivo["value"], evolucion["value"]], [0, 1, [2]], fin)
        self.assertEqual({op["code"]: op["state"] for op in evolucion["options"]},
                         {"1": "indeterminada", "2": "marcada"})
        for campo in (fin, motivo, evolucion):
            cita = campo["evidence"][0]
            self.assertEqual((cita["documento_id"], cita["pagina"]), ("D1", 1))
            self.assertTrue(cita["bloque_id"])
            self.assertIn(cita["fragmento"], CASOS["toxicidad"]["texto"])
        self.assertEqual((await self.client.get(url + "/documents/D1")).status_code, 200)


    async def test_rechaza_cita_inventada_para_una_opcion(self):
        caso = CASOS["toxicidad"]

        def respuesta_con_cita_inventada(payload):
            respuesta = respuesta_llm(payload, caso)
            entrega = json.loads(respuesta["message"]["content"])
            entrega["menciones"][0]["evidencias"][0]["fragmento"] = "Una cita que no figura en el PDF."
            respuesta["message"]["content"] = json.dumps(entrega)
            return respuesta

        self.ollama.respuesta = respuesta_con_cita_inventada
        url, estado = await self.cargar(caso, (EVOLUCION,))
        self.assertEqual(estado["state"], "completada_con_incidencias")
        resultado = (await self.client.get(url + "/result")).json()
        campo, = resultado["fields"]
        self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
        self.assertIsNone(campo["value"])
        self.assertEqual(campo["evidence"], [])
        self.assertEqual([i["code"] for i in resultado["issues"]], ["cita_no_literal"])

    async def test_resultados_y_visibilidad_r7(self):
        for nombre, esperados, visibilidad in (
            ("completada", [1, None, [1]], "incumplida"),
            ("exitus", [0, 0, None], "cumplida"),
            ("curso", [None, None, None], "no_evaluable"),
            ("pausa", [None, None, None], "no_evaluable"),
            ("silencio", [None, None, None], "no_evaluable"),
            ("coincidencia", [0, None, None], "cumplida"),
            ("otro_motivo", [0, None, None], "cumplida"),
        ):
            with self.subTest(caso=nombre):
                url, campos = await self.ejecutar(CASOS[nombre])
                self.assertEqual([campo["value"] for campo in campos], esperados)
                revision = (await self.client.get(url + "/review")).json()
                self.assertEqual(revision["fields"][1]["visibility"]["condition"]["state"], visibilidad)
                if nombre == "completada":
                    self.assertEqual({op["code"]: op["state"] for op in campos[2]["options"]},
                                     {"1": "marcada", "2": "no_marcada"})
                    negacion = campos[2]["clinicalResults"][0]["mentions"][1]
                    self.assertEqual(negacion["polarity"], "negada")
                    self.assertEqual(negacion["evidence"][0]["fragmento"], CASOS[nombre]["texto"][1])
                if nombre == "silencio":
                    self.assertEqual(campos[0]["clinicalState"], "no_encontrado")
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_alternativas_y_abstencion_con_trazabilidad(self):
        for nombre, campo, estado, numero in (
            ("contradiccion", FIN, "contradictorio", 2),
            ("episodios", EVOLUCION, "ambiguo_o_insuficiente", 2),
            ("sospecha", EVOLUCION, "ambiguo_o_insuficiente", 1),
            ("familiar", EVOLUCION, "ambiguo_o_insuficiente", 1),
            ("cobertura", EVOLUCION, "ambiguo_o_insuficiente", 1),
        ):
            with self.subTest(caso=nombre):
                caso = CASOS[nombre]
                url, (resultado,) = await self.ejecutar(caso, (campo,))
                clinico, = resultado["clinicalResults"]
                self.assertIsNone(resultado["value"])
                self.assertEqual(clinico["state"], estado)
                self.assertEqual(len(clinico["mentions"]), numero)
                self.assertEqual([m["evidence"][0]["fragmento"] for m in clinico["mentions"]], caso["texto"])
                if nombre == "episodios":
                    self.assertTrue(clinico["temporalSelectionPending"])
                    self.assertEqual(clinico["relations"][0]["kind"], "hechos_distintos")
                if nombre == "contradiccion":
                    self.assertEqual(clinico["relations"][0]["kind"], "contradiccion")
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_motivo_solo_y_correcciones_sin_incorporacion(self):
        url, (motivo,) = await self.ejecutar(CASOS["toxicidad"], (MOTIVO,))
        self.assertEqual(motivo["value"], 1)
        revision = (await self.client.get(url + "/review")).json()
        self.assertEqual(revision["fields"][0]["visibility"]["condition"]["state"], "no_evaluable")
        solicitud = json.loads(self.ollama.chats[0]["messages"][1]["content"])
        self.assertEqual(solicitud["variable"]["id"], MOTIVO)
        self.assertEqual(len(self.ollama.chats), 1)
        self.assertEqual((await self.client.delete(url)).status_code, 204)

        url, _ = await self.ejecutar(CASOS["toxicidad"])
        for version, (campo, valor) in enumerate((
            (FIN, {"kind": "code", "value": "1"}),
            (MOTIVO, {"kind": "code", "value": "0"}),
            (EVOLUCION, {"kind": "checkbox", "options": {"1": "si", "2": "no"}}),
        )):
            response = await self.client.post(url + "/review/commands", json={
                "expectedVersion": version, "fieldId": campo, "kind": "correct", "value": valor,
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["review"]["reviewedSet"]["assignments"], [])
        revision = (await self.client.get(url + "/review")).json()
        self.assertEqual(len(revision["decisions"]), 3)
        self.assertEqual(revision["fields"][1]["visibility"]["condition"]["state"], "incumplida")
        original = (await self.client.get(url + "/result")).json()["fields"]
        self.assertEqual([campo["value"] for campo in original], [0, 1, [2]])
        self.assertEqual(original[1]["evidence"][0]["fragmento"], CASOS["toxicidad"]["texto"][0])
        for via, codigo in (("redcap", "redcap_incompatible_review"), ("csv", "csv_experimental")):
            for operacion in ("alta", "actualizacion"):
                respuesta = await self.client.post(url + f"/{via}/preview", json={
                    "expectedVersion": 3, "operation": operacion, "context": {"record": "SYN-001"},
                    "identityConfirmed": True,
                })
                self.assertEqual(respuesta.status_code, 409, respuesta.text)
                self.assertEqual(respuesta.json()["detail"]["code"], codigo)
        descarga = await self.client.post(url + "/csv/download", json={"previewId": "A" * 32})
        self.assertEqual(descarga.json()["detail"]["code"], "csv_experimental")
        self.assertFalse(self.redcap.writes or self.redcap.creations or self.redcap.read_count)


CASOS = json.loads((FIXTURES / "casos.json").read_text(encoding="utf-8"))


def respuesta_llm(payload, caso):
    solicitud = json.loads(payload["messages"][1]["content"])
    definicion = solicitud["variable"]
    variable = definicion["id"]
    criterios = definicion["criterios"]
    if (criterios["options"] != OPCIONES[variable] or criterios["subject"] != "paciente"
            or not definicion["requiere_cobertura_completa"]):
        raise ValueError("La solicitud no transmite las opciones y el ámbito del lote")
    datos = caso.get("variables", {}).get(variable, {})
    bloques = solicitud["bloques"]
    menciones = []
    for indice, (linea, valor, polaridad, rol, sujeto) in enumerate(datos.get("menciones", []), 1):
        cita = caso["texto"][linea]
        bloque = next(bloque for bloque in bloques if cita in bloque["texto"])
        menciones.append({
            "id": f"M{indice}", "rol": rol, "sujeto": sujeto, "valor": valor, "polaridad": polaridad,
            "evidencias": [{"referencia": bloque["referencia"], "fragmento": cita,
                            "aporta": ["mencion", "contexto"]}],
        })
    respuesta = {
        "variable_id": variable, "desenlace_busqueda": "terminada",
        "bloques_evaluados": [bloque["referencia"] for bloque in bloques],
        "menciones": menciones, **datos.get("entrega", {}),
    }
    return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(respuesta)}}
