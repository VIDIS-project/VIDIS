"""Recorrido HTTP de las siete variables diagnósticas con fuentes sintéticas."""

import asyncio
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04.config import load_config
from src.cu04.csv_export import SyntheticFormat
from src.cu04.web import create_app
from src.cu04.web.execution import CONFIG, load_fixtures
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests import redcap_synthetic_server as redcap
from tests.fixtures.lote_101.casos import (
    DIAGNOSTICO, EDAD, FPGMX, GENES, GERMINAL, MUTACION, OPENLIS, POSITIVO, PRIMARIO, SEXO, SIN_RESPALDO,
)
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

LOTES = Path(__file__).resolve().parents[1] / "config" / "lotes"


class Lote101Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel="clinico:8b"),
            redcap=RedcapPreferences(),
        ))
        self.ollama = OllamaDoble()
        self.ruta = None
        self.destino = redcap.RedcapTransport()
        diccionario = load_config(LOTES, piloto=json.loads(load_fixtures()[CONFIG]))
        destino = replace(redcap.config(self.destino, enable_creation=True),
                          dictionary_ref=diccionario["dictionary_ref"])
        csv = SyntheticFormat("ficticio", ("actualizacion", "alta"), (("record", "demo_id"),),
                              tuple((campo, campo) for campo in POSITIVO), ())
        app = create_app(temp_root=root / "runs", settings_root=root / "settings", upload_lots=LOTES,
                         ollama_transport=self.ollama, csv_format=csv,
                         redcap_config=destino, ollama_asistida=False)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
        ))
        session = await self.client.post("/api/session", headers={"X-CU04-Session": "new"})
        self.assertEqual(session.status_code, 201, session.text)
        self.client.headers["Authorization"] = "Bearer " + session.json()["token"]

    async def obtener(self, ruta):
        respuesta = await self.client.get(ruta)
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        return respuesta.json()

    async def ejecutar(self, datos, *, texto=False, original=None, parcial=False):
        def responder(payload):
            solicitud = json.loads(payload["messages"][1]["content"])
            variable = solicitud["variable"]["id"]
            self.variables.append(variable)
            bloques = solicitud["bloques"]
            menciones = []
            for indice, (pasaje, valor, *ajustes) in enumerate(datos[variable], 1):
                opciones = ajustes[0] if ajustes else {}
                bloque = next(bloque for bloque in bloques if pasaje in bloque["texto"])
                cita = opciones.get("cita", pasaje)
                referencia = {"bloque_id": bloque["referencia"]} if texto else bloque["referencia"]
                evidencias = [{"referencia": referencia, "fragmento": cita, "aporta": ["mencion"]}]
                if "cita_adicional" in opciones:
                    evidencias.append({**evidencias[0], "fragmento": opciones["cita_adicional"]})
                menciones.append({
                    "id": f"M{indice}", "rol": opciones.get("rol", "candidato"),
                    "sujeto": opciones.get("sujeto", "paciente"),
                    "polaridad": opciones.get("polaridad", "afirmada"),
                    "valor": valor, "evidencias": evidencias,
                })
            referencias = [bloque["referencia"] for bloque in bloques]
            respuesta = {
                "variable_id": variable, "desenlace_busqueda": "interrumpida" if parcial else "terminada",
                "bloques_evaluados": [] if parcial else referencias,
                "bloques_parciales": referencias if parcial else [],
                "menciones": menciones,
            }
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(respuesta)}}

        if self.ruta:
            self.assertEqual((await self.client.delete(self.ruta)).status_code, 204)
        self.variables = []
        self.ollama.respuesta = responder
        if original is None:
            frases = dict.fromkeys(pasaje for casos in datos.values() for pasaje, *_ in casos)
            original = "Informe del paciente:\n" + "\n".join(frases)
        seleccion = {"singlePatient": True, "fieldIds": list(datos)}
        if texto:
            respuesta = await self.client.post("/api/executions/text", json={
                **seleccion, "schemaVersion": "1.1", "text": original,
            })
        else:
            respuesta = await self.client.post("/api/executions/uploads",
                data={"selection": json.dumps(seleccion)},
                files={"files": ("sintetico.pdf", pdf_sintetico(original), "application/pdf")},
            )
        self.assertEqual(respuesta.status_code, 202, respuesta.text)
        ruta = self.ruta = respuesta.headers["location"]
        async with asyncio.timeout(10):
            while (estado := await self.obtener(ruta))["state"] in ("recibida", "en_curso"):
                await asyncio.sleep(.01)
        self.assertIn(estado["state"], ("completada", "completada_con_incidencias"), estado)
        resultado = await self.obtener(ruta + "/result")
        self.assertCountEqual(self.variables, datos)
        return ruta, {campo["id"]: campo for campo in resultado["fields"]}

    async def test_recorrido_de_las_siete_variables_en_pdf_y_texto(self):
        catalogo = await self.obtener("/api/presentation?version=1.1")
        self.assertTrue(set(POSITIVO) <= set(catalogo["uploadFieldIds"]))
        self.assertFalse(set(POSITIVO) & set(catalogo["fieldIds"]))
        self.assertTrue({
            "linea_qt_1", "linea_qt_2", "quimioterapia_completada", "fenotipo_dpyd", "reducci_n_dosis",
        } <= set(catalogo["uploadFieldIds"]))
        filas_historicas = [campo for grupo in catalogo["catalog"] for campo in grupo["fields"]
                            if campo["row"] is not None]
        self.assertEqual(len(filas_historicas), 75)
        for texto in (False, True):
            with self.subTest(texto=texto):
                ruta, campos = await self.ejecutar(POSITIVO, texto=texto)
                self.assertEqual(set(campos), set(POSITIVO))
                self.assertEqual(campos[OPENLIS]["value"], "A001")
                self.assertIsNone(campos[FPGMX]["value"])
                self.assertEqual(campos[FPGMX]["preparationState"], "sin_dato")
                self.assertEqual([e["fragmento"] for e in campos[FPGMX]["evidence"]], ["Código FPGMX: A001."])
                self.assertIn("duplicidad literal", campos[FPGMX]["reason"])
                respuesta = await self.client.post(ruta + "/review/commands", json={
                    "fieldId": FPGMX, "kind": "accept", "expectedVersion": 0,
                })
                self.assertEqual(respuesta.status_code, 200, respuesta.text)
                decision, = respuesta.json()["review"]["decisions"]
                self.assertEqual({origin["resultId"] for origin in decision["originalOrigins"]}, {
                    campos[OPENLIS]["clinicalResults"][0]["resultId"],
                    campos[FPGMX]["clinicalResults"][0]["resultId"],
                })
                self.assertEqual(campos[SEXO]["value"], 2)
                self.assertEqual(campos[GERMINAL]["value"], 1)
                self.assertEqual(campos[EDAD]["displayValue"], "62 años")
                self.assertEqual(campos[EDAD]["preparationState"], "pendiente")
                self.assertEqual(campos[PRIMARIO]["value"], 1)
                revision = await self.obtener(ruta + "/review")
                genes = next(campo for campo in revision["fields"] if campo["fieldId"] == GENES)
                self.assertEqual(genes["visibility"]["condition"]["state"], "cumplida")
                self.assertEqual(revision["reviewedSet"]["assignments"], [])
                opciones = {opcion["code"]: opcion["state"] for opcion in campos[GENES]["options"]}
                self.assertEqual(opciones["13"], "marcada")
                self.assertEqual({estado for codigo, estado in opciones.items() if codigo != "13"},
                                 {"indeterminada"})
                evidencia = campos[EDAD]["evidence"][0]
                if texto:
                    fuente = await self.client.get(ruta + "/text-blocks/T1")
                    self.assertEqual(fuente.status_code, 200)
                    self.assertEqual(evidencia["bloque_id"], "T1")
                    self.assertEqual(fuente.json()["text"][evidencia["inicio"]:evidencia["fin"]], evidencia["fragmento"])
                else:
                    self.assertEqual((evidencia["documento_id"], evidencia["pagina"]), ("D1", 1))
                    self.assertTrue(evidencia["bloque_id"])
                    fuente = await self.client.get(ruta + "/documents/D1")
                    self.assertEqual(fuente.status_code, 200)
                    self.assertTrue(fuente.content.startswith(b"%PDF"))

    def comprobar_rechazo(self, campo, cita):
        self.assertIsNone(campo["value"])
        self.assertIsNone(campo["displayValue"])
        self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
        self.assertEqual(campo["preparationState"], "pendiente")
        self.assertEqual(campo["suggestions"], [])
        mencion, = campo["clinicalResults"][0]["mentions"]
        self.assertEqual(mencion["role"], "contextual")
        self.assertIsNone(mencion["value"])
        self.assertEqual([e["fragmento"] for e in mencion["evidence"]], [cita])

    async def test_cita_literal_no_basta_para_acreditar_la_propuesta(self):
        for campo, pasaje, valor, recorte in SIN_RESPALDO:
            with self.subTest(campo=campo, pasaje=pasaje):
                cita = recorte or pasaje
                _, campos = await self.ejecutar({campo: [(pasaje, valor, {"cita": cita})]})
                self.comprobar_rechazo(campos[campo], cita)
                if campo == GENES:
                    self.assertTrue(all(opcion["state"] == "indeterminada" for opcion in campos[campo]["options"]))

    async def test_texto_recortado_y_atribucion_familiar(self):
        falso = "Mutación germinal patogénica BRCA1 confirmada en un familiar."
        ambito = "Antecedentes familiares:\n" + MUTACION
        for original, pasaje, cita in (
            (falso, falso, MUTACION[:-1]),
            (ambito, MUTACION, MUTACION),
            ("Informe del paciente:\nSe desconoce si:\n" + MUTACION, MUTACION, MUTACION),
            ("Informe del paciente:\nInforme genético familiar:\n" + MUTACION, MUTACION, MUTACION),
        ):
            with self.subTest(original=original):
                ruta, campos = await self.ejecutar({
                    GENES: [(pasaje, "BRCA1", {"cita": cita})],
                }, original=original, texto=True)
                self.comprobar_rechazo(campos[GENES], cita)
                evidencia, = campos[GENES]["evidence"]
                fuente = (await self.obtener(ruta + "/text-blocks/T1"))["text"]
                self.assertEqual(fuente[evidencia["inicio"]:evidencia["fin"]], cita)

    async def test_apc_y_brca1_exigen_respaldo_individual_y_no_ejecutan_33(self):
        apc = "Mutación germinal patogénica APC confirmada."
        ruta, campos = await self.ejecutar({GENES: [(apc, "APC"), (MUTACION, "BRCA1")]})
        campo = campos[GENES]
        self.assertEqual(campo["value"], [0, 13])
        revision = await self.obtener(ruta + "/review")
        self.assertEqual(revision["fields"][0]["visibility"]["condition"]["state"], "no_evaluable")
        self.assertEqual(
            {m["value"]["value"]: m["evidence"][0]["fragmento"] for m in campo["clinicalResults"][0]["mentions"]},
            {"APC": apc, "BRCA1": MUTACION},
        )
        self.assertEqual(revision["reviewedSet"]["assignments"], [])

    async def comando(self, ruta, campo, version, kind, **datos):
        return await self.client.post(ruta + "/review/commands", json={
            "fieldId": campo, "kind": kind, "expectedVersion": version, **datos,
        })

    async def test_pistas_previas_y_propuestas_degradadas_no_son_confirmables(self):
        tumor = "tipo_tumor1"
        ruta, campos = await self.ejecutar({
            OPENLIS: [("Código OpenLis: A002.", "A002", {"cita": "Código OpenLis: A003."})],
            SEXO: [("Se descartó: Sexo registrado: Mujer.", "Mujer", {"cita": "Sexo registrado: Mujer."})],
            tumor: [("Tipo de tumor: Sólido.", "Sólido", {"cita": "Tipo de tumor sólido."})],
        })
        resultado = await self.obtener(ruta + "/result")
        self.assertIn("cita_no_literal", {incidencia["code"] for incidencia in resultado["issues"]})
        for campo in (OPENLIS, SEXO):
            with self.subTest(campo=campo):
                self.assertIsNone(campos[campo]["value"])
                self.assertEqual(campos[campo]["suggestions"], [])
                id_resultado = campos[campo]["clinicalResults"][0]["resultId"]
                for id_mencion in ("M1", "revision-M1"):
                    respuesta = await self.comando(ruta, campo, 0, "confirm_suggestion", suggestionOrigin={
                        "resultId": id_resultado, "mentionId": id_mencion,
                    })
                    self.assertEqual(respuesta.status_code, 422, respuesta.text)
        sugerencia, = campos[tumor]["suggestions"]
        respuesta = await self.comando(ruta, tumor, 0, "confirm_suggestion", suggestionOrigin={
            "resultId": sugerencia["resultId"], "mentionId": sugerencia["mentionId"],
        })
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        decision, = respuesta.json()["review"]["decisions"]
        self.assertEqual(decision["value"], {"kind": "code", "value": "1"})

    async def test_codigos_literales_y_dependencia_sin_antecedente_utilizable(self):
        for openlis, fpgmx, el_primero, el_segundo, estado in (
            ("00Ab-01/2_3.4", "00Ab-01/2_3.4", "00Ab-01/2_3.4", None, "sin_dato"),
            ("0007", "007", "0007", "007", "validado"),
            ("0007-a", "0007-A", "0007-a", "0007-A", "validado"),
            ("0007-A", "0007/A", "0007-A", "0007/A", "validado"),
            (None, "00Ab-01", None, None, "pendiente"),
            ("00Ab-01", None, "00Ab-01", None, "sin_dato"),
        ):
            with self.subTest(openlis=openlis, fpgmx=fpgmx):
                _, campos = await self.ejecutar({
                    OPENLIS: [(f"Código OpenLis: {openlis}.", openlis)] if openlis else [],
                    FPGMX: [(f"Código FPGMX: {fpgmx}.", fpgmx)] if fpgmx else [],
                }, texto=True)
                self.assertEqual(campos[OPENLIS]["value"], el_primero)
                self.assertEqual(campos[FPGMX]["value"], el_segundo)
                self.assertEqual(campos[FPGMX]["preparationState"], estado)
                if fpgmx and openlis is None:
                    self.assertIn("antecedente", campos[FPGMX]["reason"])
                    self.assertEqual(campos[FPGMX]["clinicalResults"][0]["mentions"][0]["value"]["value"], fpgmx)

        _, campos = await self.ejecutar({FPGMX: [("Código FPGMX: 00Ab-01.", "00Ab-01")]})
        self.assertEqual(list(campos), [FPGMX])
        self.assertIsNone(campos[FPGMX]["value"])
        self.assertIsNone(campos[FPGMX]["visibility"])
        self.assertEqual(campos[FPGMX]["clinicalState"], "respaldado")

    async def test_correccion_de_openlis_invalida_decision_fpgmx_y_revalida_longitud(self):
        ruta, _ = await self.ejecutar({
            OPENLIS: [("Código OpenLis: 0001.", "0001")],
            FPGMX: [("Código FPGMX: 0002.", "0002")],
        })
        aceptada = await self.comando(ruta, FPGMX, 0, "accept")
        self.assertEqual(aceptada.status_code, 200, aceptada.text)
        demasiado = await self.comando(ruta, OPENLIS, 1, "correct", value={"kind": "text", "value": "A" * 8001})
        self.assertEqual(demasiado.status_code, 422, demasiado.text)
        corregida = await self.comando(ruta, OPENLIS, 1, "correct", value={"kind": "text", "value": "0002"})
        self.assertEqual(corregida.status_code, 200, corregida.text)
        revision = corregida.json()["review"]
        segundo = next(campo for campo in revision["fields"] if campo["fieldId"] == FPGMX)
        self.assertEqual(segundo["invalidation"]["previousDecision"]["value"]["value"], "0002")
        self.assertEqual(segundo["validation"], "sin_valor")
        automatico = {campo["id"]: campo for campo in (await self.obtener(ruta + "/result"))["fields"]}
        self.assertEqual(automatico[OPENLIS]["value"], "0001")
        self.assertEqual(automatico[FPGMX]["value"], "0002")
        self.assertEqual(revision["reviewedSet"]["assignments"], [])

    async def test_r2_reevaluada_por_decision_humana_sin_asignaciones(self):
        ruta, campos = await self.ejecutar({GERMINAL: POSITIVO[GERMINAL], GENES: POSITIVO[GENES]})
        self.assertEqual(campos[GERMINAL]["value"], 1)
        aceptada = await self.comando(ruta, GENES, 0, "accept")
        self.assertEqual(aceptada.status_code, 200, aceptada.text)
        corregida = await self.comando(ruta, GERMINAL, 1, "correct", value={"kind": "code", "value": "0"})
        self.assertEqual(corregida.status_code, 200, corregida.text)
        revision = corregida.json()["review"]
        genes = next(campo for campo in revision["fields"] if campo["fieldId"] == GENES)
        self.assertEqual(genes["visibility"]["condition"]["state"], "incumplida")
        self.assertIsNotNone(genes["invalidation"])
        self.assertEqual(revision["reviewedSet"]["assignments"], [])

    async def test_bloqueo_institucional_por_pdf_y_texto_tras_correccion(self):
        for texto in (False, True):
            with self.subTest(texto=texto):
                ruta, _ = await self.ejecutar({OPENLIS: POSITIVO[OPENLIS]}, texto=texto)
                correccion = await self.comando(ruta, OPENLIS, 0, "correct", value={
                    "kind": "text", "value": "00Ab-09/2",
                })
                self.assertEqual(correccion.status_code, 200, correccion.text)
                revision = correccion.json()["review"]
                self.assertEqual(revision["reviewedSet"]["assignments"], [])
                self.assertEqual(revision["decisions"][0]["value"]["value"], "00Ab-09/2")
                for destino, codigo_pdf in (("redcap", "redcap_incompatible_review"), ("csv", "csv_experimental")):
                    for operacion in ("alta", "actualizacion"):
                        respuesta = await self.client.post(ruta + f"/{destino}/preview", json={
                            "expectedVersion": revision["version"], "operation": operacion,
                            "identityConfirmed": True, "context": {"record": "SYN-001", "event": "basal_arm_1"},
                        })
                        self.assertEqual(respuesta.status_code, 409, respuesta.text)
                        self.assertEqual(respuesta.json()["detail"]["code"],
                                         "text_review_only" if texto else codigo_pdf)
                respuesta = await self.client.post(ruta + "/csv/download", json={"previewId": "A" * 32})
                self.assertEqual(respuesta.status_code, 409, respuesta.text)
                self.assertEqual(respuesta.json()["detail"]["code"],
                                 "text_review_only" if texto else "csv_experimental")
                self.assertFalse(self.destino.read_count or self.destino.writes or self.destino.creations)

    async def test_cobertura_parcial_no_promueve_y_silencio_no_es_no(self):
        _, campos = await self.ejecutar({GERMINAL: POSITIVO[GERMINAL], SEXO: []}, parcial=True)
        for campo in campos.values():
            self.assertIsNone(campo["value"])
            self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
        _, campos = await self.ejecutar({GERMINAL: []})
        self.assertIsNone(campos[GERMINAL]["value"])
        self.assertEqual(campos[GERMINAL]["clinicalState"], "no_encontrado")

    async def test_conflictos_documentales_impiden_comparar_o_elegir(self):
        primero = "Código OpenLis: A001."
        segundo = "Código OpenLis: A009."
        fpgmx = "Código FPGMX: A001."
        for citas in ([(primero, "A001")], [(primero, "A001"), (segundo, "A009")]):
            with self.subTest(citas=citas):
                _, campos = await self.ejecutar({OPENLIS: citas, FPGMX: [(fpgmx, "A001")]},
                    original="Informe del paciente:\n" + "\n".join((primero, fpgmx, segundo)))
                self.assertIsNone(campos[OPENLIS]["value"])
                self.assertIsNone(campos[FPGMX]["value"])
                self.assertEqual(campos[FPGMX]["preparationState"], "pendiente")
                menciones = campos[OPENLIS]["clinicalResults"][0]["mentions"]
                self.assertEqual([m["evidence"][0]["fragmento"] for m in menciones], [cita for cita, _ in citas])

        original = "Informe del paciente:\n" + DIAGNOSTICO + "\nConstan dos tumores primarios."
        _, campos = await self.ejecutar({
            EDAD: [(DIAGNOSTICO, "62 años")], PRIMARIO: [(DIAGNOSTICO, "Colon")],
            SEXO: [("Sexo registrado: Mujer.", "Mujer")],
        }, original=original + "\nSexo registrado: Mujer.", texto=True)
        for campo in (EDAD, PRIMARIO):
            self.comprobar_rechazo(campos[campo], DIAGNOSTICO)
        self.assertEqual(campos[SEXO]["value"], 2)

    async def test_alternativa_tras_punto_y_coma_sigue_siendo_ambigua(self):
        cita = "Edad al diagnóstico del único tumor del estudio: 62 años"
        original = "Informe del paciente:\n" + cita + "; o 64 años."
        _, campos = await self.ejecutar({EDAD: [(cita, "62 años")]}, original=original, texto=True)
        self.comprobar_rechazo(campos[EDAD], cita)

    async def test_cita_rechazada_no_se_oculta_detras_de_otra_cita_valida(self):
        for texto in (False, True):
            with self.subTest(texto=texto):
                cita = "Código OpenLis: 00A-1."
                ruta, campos = await self.ejecutar({
                    OPENLIS: [(cita, "00A-1", {"cita_adicional": "Código OpenLis: 00A-2."})],
                    SEXO: POSITIVO[SEXO],
                }, texto=texto)
                self.comprobar_rechazo(campos[OPENLIS], cita)
                self.assertEqual(campos[SEXO]["value"], 2)
                resultado = await self.obtener(ruta + "/result")
                self.assertIn("cita_no_literal", {incidencia["code"] for incidencia in resultado["issues"]})

    async def test_opciones_del_primario_y_categoria_pendiente(self):
        for pasaje, valor, esperado in (
            ("Localización primaria del único tumor del estudio: sarcoma.", "Sarcoma", 16),
            ("Diagnóstico del único tumor del estudio: sarcoma, a los 62 años.", "Sarcoma", None),
            ("Localización primaria del único tumor del estudio: sitio ficticio.", "Otros (especificar)", None),
        ):
            with self.subTest(pasaje=pasaje):
                _, campos = await self.ejecutar({PRIMARIO: [(pasaje, valor)]})
                self.assertEqual(list(campos), [PRIMARIO])
                campo = campos[PRIMARIO]
                self.assertEqual(campo["value"], esperado)
                self.assertNotIn("777", campo["editor"]["options"])
                if esperado is None:
                    self.assertEqual(campo["suggestions"], [])

    async def test_negacion_incertidumbre_y_preguntas_no_acreditan_afirmaciones(self):
        for campo, pasaje, valor in (
            (GERMINAL, "Mutación germinal patogénica no confirmada.", "Sí"),
            (GERMINAL, "Mutación germinal patogénica posiblemente confirmada.", "Sí"),
            (GERMINAL, "Mutación germinal patogénica NO confirmada.", "Sí"),
            (GERMINAL, "Mutación germinal patogénica POSIBLEMENTE confirmada.", "Sí"),
            (GERMINAL, "Mutación germinal patogénica BRCA1 confirmada?", "Sí"),
            (SEXO, "Sexo registrado: Mujer?", "Mujer"),
        ):
            citas = (pasaje, pasaje[:-1]) if pasaje.endswith("?") else (pasaje,)
            for texto in (False, True):
                for cita in citas:
                    with self.subTest(pasaje=pasaje, cita=cita, texto=texto):
                        _, campos = await self.ejecutar({campo: [(pasaje, valor, {"cita": cita})]}, texto=texto)
                        self.comprobar_rechazo(campos[campo], cita)
                        evidencia, = campos[campo]["evidence"]
                        if texto:
                            self.assertEqual(evidencia["bloque_id"], "T1")
                            self.assertEqual(evidencia["fin"] - evidencia["inicio"], len(cita))
                        else:
                            self.assertEqual((evidencia["documento_id"], evidencia["pagina"]), ("D1", 1))
                            self.assertTrue(evidencia["bloque_id"])

    async def test_confirmacion_germinal_sin_gen_o_fuera_del_repertorio(self):
        for pasaje in (
            "Mutación germinal patogénica confirmada.",
            "Mutación germinal patogénica TP53 confirmada.",
        ):
            for texto in (False, True):
                with self.subTest(pasaje=pasaje, texto=texto):
                    ruta, campos = await self.ejecutar({GERMINAL: [(pasaje, "Sí")], GENES: []}, texto=texto)
                    self.assertEqual(campos[GERMINAL]["value"], 1)
                    self.assertEqual(campos[GERMINAL]["evidence"][0]["fragmento"], pasaje)
                    self.assertTrue(all(opcion["state"] == "indeterminada" for opcion in campos[GENES]["options"]))
                    revision = await self.obtener(ruta + "/review")
                    genes = next(campo for campo in revision["fields"] if campo["fieldId"] == GENES)
                    self.assertEqual(genes["visibility"]["condition"]["state"], "cumplida")

    async def test_pregunta_no_contradice_el_sexo_registrado(self):
        pregunta = "Sexo registrado: Hombre?"
        afirmacion = "Sexo registrado: Mujer."
        for texto in (False, True):
            with self.subTest(texto=texto):
                _, campos = await self.ejecutar({SEXO: [(afirmacion, "Mujer")]}, texto=texto,
                    original=f"Informe del paciente:\n{pregunta} {afirmacion}")
                self.assertEqual(campos[SEXO]["value"], 2)
                self.assertEqual(campos[SEXO]["evidence"][0]["fragmento"], afirmacion)
