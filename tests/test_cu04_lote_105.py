"""Recorrido sintético DOC → CLI → RCP → REV de la fila 459."""

import asyncio
import json
from dataclasses import replace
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
from tests.fixtures.lote_105.casos import (
    AMBITO_INCIERTO, CAMPO, DISCORDANTE, EXPLICITO, FAMILIAR, SIN_FENOTIPO, SOSPECHA,
)
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

DIRECTORIO_COMUN = Path(__file__).resolve().parents[1] / "config" / "lotes"
LOTE = DIRECTORIO_COMUN / "105-fenotipo-dpyd.json"
ARCHIVO = "pgx-sintetico.pdf"


class Lote105Test(unittest.IsolatedAsyncioTestCase):
    async def iniciar(self, *, comun=False):
        root = Path(self.enterContext(TemporaryDirectory(prefix="cu04-105-")))
        lotes = root / "lotes"
        lotes.mkdir()
        if comun:
            lotes = DIRECTORIO_COMUN
        else:
            copyfile(LOTE, lotes / LOTE.name)
        self.ollama = OllamaDoble()
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel="clinico:8b"),
            redcap=RedcapPreferences(),
        ))
        self.destino = redcap.RedcapTransport()
        diccionario = load_config(lotes, piloto=json.loads(load_fixtures()[CONFIG]))
        destino = replace(redcap.config(self.destino, enable_creation=True),
                          dictionary_ref=diccionario["dictionary_ref"])
        csv = SyntheticFormat("ficticio", ("actualizacion", "alta"), (("record", "demo_id"),), ((CAMPO, CAMPO),), ())
        app = create_app(temp_root=root / "runs", settings_root=root / "settings", upload_lots=lotes,
                         ollama_transport=self.ollama, ollama_asistida=False, csv_format=csv, redcap_config=destino)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
        ))
        session = await self.client.post("/api/session", headers={"X-CU04-Session": "new"})
        self.assertEqual(session.status_code, 201, session.text)
        self.client.headers["Authorization"] = "Bearer " + session.json()["token"]

    async def get(self, ruta):
        response = await self.client.get(ruta)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def ejecutar(self, *menciones, seleccion=(CAMPO,), desenlace="terminada",
                       relacion=None, motivo=None, temporal=False, cita_inventada=False):
        def respuesta(payload):
            solicitud = json.loads(payload["messages"][1]["content"])
            variable = solicitud["variable"]["id"]
            bloques = solicitud["bloques"]
            contenido = {
                "variable_id": variable, "desenlace_busqueda": desenlace,
                "bloques_evaluados": [bloque["referencia"] for bloque in bloques],
                "menciones": [],
            }
            if variable == CAMPO:
                contenido["menciones"] = [
                    mencion.propuesta(f"M{i}", next(
                        bloque["referencia"] for bloque in bloques if mencion.cita in bloque["texto"]
                    ), cita_inventada=cita_inventada)
                    for i, mencion in enumerate(menciones, 1)
                ]
                if relacion:
                    contenido["relaciones"] = [{"primera_id": "M1", "segunda_id": "M2", "tipo": relacion}]
                if motivo:
                    contenido["motivo_contextual"] = motivo
                contenido["seleccion_temporal_pendiente"] = temporal
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}

        self.ollama.respuesta = respuesta
        pdf = pdf_sintetico("\n".join(mencion.cita for mencion in menciones))
        response = await self.client.post("/api/executions/uploads",
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": seleccion})},
            files={"files": (ARCHIVO, pdf, "application/pdf")},
        )
        self.assertEqual(response.status_code, 202, response.text)
        ruta = response.headers["location"]
        async with asyncio.timeout(10):
            while (estado := await self.get(ruta))["state"] in ("en_curso", "recibida"):
                await asyncio.sleep(.01)
        return ruta, estado

    async def resultado(self, *menciones, seleccion=(CAMPO,), **opciones):
        ruta, estado = await self.ejecutar(*menciones, seleccion=seleccion, **opciones)
        self.assertIn(estado["state"], ("completada", "completada_con_incidencias"), estado)
        resultado = await self.get(ruta + "/result")
        self.assertEqual([campo["id"] for campo in resultado["fields"]], list(seleccion))
        return ruta, resultado["fields"]

    async def test_candidato_literal_en_seleccion_parcial(self):
        await self.iniciar()
        catalogo = await self.get("/api/presentation")
        self.assertCountEqual(catalogo["uploadFieldIds"], [
            *catalogo["fieldIds"], "genotipo_dpyd_1", "genotipo_dpyd_2", "genotipo_dpyd_3", "genotipo_dpyd_4", CAMPO,
        ])
        ruta, (campo,) = await self.resultado(EXPLICITO)
        self.assertEqual(campo["row"], 459)
        self.assertEqual(campo["clinicalState"], "respaldado")
        self.assertEqual(campo["preparationState"], "pendiente")
        self.assertEqual(campo["incorporationState"], "pendiente")
        self.assertEqual(campo["value"], "metabolizador intermedio")
        self.assertEqual(campo["displayValue"], "metabolizador intermedio")
        self.assertEqual(campo["editor"]["kind"], "text")
        self.assertIsNone(campo["editor"]["maxLength"])
        cita, = campo["evidence"]
        self.assertEqual((cita["documento_id"], cita["archivo"], cita["pagina"], cita["fragmento"]),
                         ("D1", ARCHIVO, 1, EXPLICITO.cita))
        self.assertTrue(cita["bloque_id"])
        self.assertEqual((await self.client.get(ruta + "/documents/D1")).status_code, 200)
        solicitud, = [json.loads(chat["messages"][1]["content"]) for chat in self.ollama.chats]
        self.assertEqual(solicitud["variable"]["id"], CAMPO)

    async def test_resultados_analiticos_y_ausencia_de_variantes_sin_fenotipo(self):
        await self.iniciar()
        for mencion in SIN_FENOTIPO:
            with self.subTest(cita=mencion.cita):
                ruta, (campo,) = await self.resultado(mencion)
                self.comprobar_abstencion(campo, "no_encontrado", mencion)
                conservada, = campo["clinicalResults"][0]["mentions"]
                self.assertIsNone(conservada["value"])
                self.assertEqual((await self.client.delete(ruta)).status_code, 204)

    def comprobar_abstencion(self, campo, estado, *menciones):
        self.assertIsNone(campo["value"])
        self.assertIsNone(campo["displayValue"])
        self.assertEqual(campo["clinicalState"], estado)
        self.assertEqual(campo["preparationState"], "pendiente")
        self.assertEqual([cita["fragmento"] for cita in campo["evidence"]], [m.cita for m in menciones])
        resultado, = campo["clinicalResults"]
        self.assertEqual(
            [(m["subject"], m["polarity"], m["role"], m["value"]) for m in resultado["mentions"]],
            [(m.sujeto, m.polaridad, m.rol,
              {"kind": "text", "value": m.valor} if m.valor is not None else None) for m in menciones],
        )
        return resultado

    async def test_sospecha_sujeto_y_ambito_incierto_conservan_contexto(self):
        await self.iniciar()
        for mencion, estado, motivo in (
            (SOSPECHA, "ambiguo_o_insuficiente", "Se documenta una sospecha."),
            (FAMILIAR, "no_encontrado", None),
            (AMBITO_INCIERTO, "ambiguo_o_insuficiente", "El informe no identifica al paciente."),
        ):
            with self.subTest(cita=mencion.cita):
                ruta, (campo,) = await self.resultado(mencion, motivo=motivo)
                self.comprobar_abstencion(campo, estado, mencion)
                self.assertEqual((await self.client.delete(ruta)).status_code, 204)

    async def test_alternativas_discordantes_y_seleccion_temporal_pendiente(self):
        await self.iniciar()
        for relacion, temporal, estado in (
            ("contradiccion", False, "contradictorio"),
            ("hechos_distintos", True, "respaldado"),
        ):
            with self.subTest(relacion=relacion):
                ruta, (campo,) = await self.resultado(EXPLICITO, DISCORDANTE, relacion=relacion, temporal=temporal)
                resultado = self.comprobar_abstencion(campo, estado, EXPLICITO, DISCORDANTE)
                self.assertEqual(resultado["temporalSelectionPending"], temporal)
                self.assertEqual([r["kind"] for r in resultado["relations"]], [relacion])
                self.assertEqual((await self.client.delete(ruta)).status_code, 204)

    async def test_cobertura_insuficiente_y_cita_inventada(self):
        await self.iniciar()
        ruta, (campo,) = await self.resultado(EXPLICITO, desenlace="truncada")
        resultado = self.comprobar_abstencion(campo, "ambiguo_o_insuficiente", EXPLICITO)
        self.assertEqual(resultado["coverage"]["outcome"], "truncada")
        self.assertEqual((await self.client.delete(ruta)).status_code, 204)
        ruta, estado = await self.ejecutar(EXPLICITO, cita_inventada=True)
        self.assertEqual(estado["state"], "completada_con_incidencias")
        payload = await self.get(ruta + "/result")
        campo, = payload["fields"]
        self.comprobar_abstencion(campo, "ambiguo_o_insuficiente")
        self.assertIn("cita_no_literal", {issue["code"] for issue in payload["issues"]})
        self.assertEqual((await self.client.get(ruta + "/review")).status_code, 200)

    async def test_revision_conserva_original_y_bloquea_destinos(self):
        await self.iniciar()
        ruta, (campo,) = await self.resultado(EXPLICITO)
        original = {"kind": "text", "value": EXPLICITO.valor}
        correccion = {"kind": "text", "value": "Metabolizador intermedio (transcripción revisada)"}
        resultado, = campo["clinicalResults"]
        mencion, = resultado["mentions"]
        origen = {"resultId": resultado["resultId"], "mentionId": mencion["mentionId"]}
        self.assertEqual(mencion["evidence"][0]["fragmento"], EXPLICITO.cita)
        for version, comando, esperado in (
            (0, {"kind": "accept"}, original),
            (1, {"kind": "correct", "value": correccion}, correccion),
        ):
            with self.subTest(comando=comando["kind"]):
                response = await self.client.post(ruta + "/review/commands", json={
                    "fieldId": CAMPO, "expectedVersion": version, **comando,
                })
                self.assertEqual(response.status_code, 200, response.text)
                revision = response.json()["review"]
                decision, = revision["decisions"]
                self.assertEqual(decision["kind"], comando["kind"])
                self.assertEqual(decision["value"], esperado)
                self.assertEqual(decision["originalValue"], original)
                self.assertEqual(decision["originalOrigins"], [origen])
                self.assertEqual(revision["fields"][0]["incorporation"]["state"], "pendiente")
                self.assertEqual(revision["reviewedSet"]["assignments"], [])
                self.assertEqual((await self.get(ruta + "/result"))["fields"], [campo])
                for destino, codigo in (("redcap", "redcap_incompatible_review"), ("csv", "csv_experimental")):
                    for operacion in ("alta", "actualizacion"):
                        response = await self.client.post(ruta + f"/{destino}/preview", json={
                            "expectedVersion": revision["version"], "operation": operacion,
                            "identityConfirmed": True, "context": {"record": "SYN-001", "event": "basal_arm_1"},
                        })
                        self.assertEqual(response.status_code, 409, response.text)
                        self.assertEqual(response.json()["detail"]["code"], codigo)

        response = await self.client.post(ruta + "/csv/download", json={"previewId": "A" * 32})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "csv_experimental")
        self.assertFalse(self.destino.read_count or self.destino.writes or self.destino.creations)

    async def test_descubrimiento_y_coexistencia_desde_directorio_comun(self):
        await self.iniciar(comun=True)
        catalogo = await self.get("/api/presentation")
        seleccion = ("tipo_tumor1", "linea_qt_2", "quimioterapia_completada", CAMPO)
        for campo in seleccion:
            self.assertEqual(catalogo["uploadFieldIds"].count(campo), 1)
        self.assertNotIn(CAMPO, catalogo["fieldIds"])
        self.assertFalse({"fenotipo_dpyd_uracil", "fenotipo_dpyd_ratio_uracil"} & set(catalogo["uploadFieldIds"]))
        _, campos = await self.resultado(EXPLICITO, seleccion=seleccion)
        self.assertEqual([campo["row"] for campo in campos], [309, 369, 391, 459])
        self.assertEqual(campos[-1]["displayValue"], EXPLICITO.valor)
