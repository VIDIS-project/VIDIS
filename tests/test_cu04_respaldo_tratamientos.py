"""Regresiones HTTP de F01–F02 con PDF y transporte Ollama sintéticos."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from httpx import ASGITransport, AsyncClient

from src.cu04.web import create_app
from src.cu04.web.settings import InferencePreferences, PreferenceFile, Preferences, RedcapPreferences
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

DPYD = "fenotipo_dpyd"
FIN = "quimioterapia_completada"
MOTIVO = "motivo_fin_quimioterapia"
SEGUIMIENTO = "fecha_ultimo_seguimiento_l"

# Reproducciones de audit.py del paquete de entrega de auditoría.
AUDITORIA = (
    ("dpyd-mal-atribuido", DPYD, "Genotipo DPYD: variante sintética Q; puntuación de actividad 1,5.",
     "metabolizador intermedio", "afirmada"),
    ("dpyd-no-literal", DPYD, "Fenotipo DPYD: metabolizador normal.",
     "metabolizador intermedio", "afirmada"),
    ("linea-mal-atribuida", "linea_qt_2", "Se administró Esquema Ópalo como tercera línea de quimioterapia.",
     "Esquema Ópalo", "afirmada"),
    ("seguimiento-mal-atribuido", SEGUIMIENTO, "El último seguimiento de la segunda línea fue el 13/04/2025.",
     "13/04/2025", "afirmada"),
    ("fin-activo-mal-atribuido", FIN, "Quimioterapia en curso; quedan dos ciclos previstos.",
     "curso completado", "negada"),
)


class RespaldoTratamientosTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        PreferenceFile(root / "settings").save(Preferences(
            inference=InferencePreferences(mode="local", localModel="clinico:8b"),
            redcap=RedcapPreferences(),
        ))
        self.ollama = OllamaDoble()
        app = create_app(temp_root=root / "runs", settings_root=root / "settings",
                         upload_lots=Path("config/lotes"), ollama_transport=self.ollama, ollama_asistida=False)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
        ))
        response = await self.client.post("/api/session", headers={"X-CU04-Session": "new"})
        self.assertEqual(response.status_code, 201, response.text)
        self.client.headers["Authorization"] = "Bearer " + response.json()["token"]

    async def ejecutar(self, datos, *, parcial=False, relaciones=(), malformada=None, motivo=None):
        def respuesta(payload):
            entrada = json.loads(payload["messages"][1]["content"])
            variable = entrada["variable"]["id"]
            bloques = entrada["bloques"]
            menciones = []
            for indice, (texto, valor, opciones) in enumerate(datos[variable], 1):
                cita = opciones.get("cita", texto)
                referencia = next(b["referencia"] for b in bloques if texto in b["texto"])
                evidencia = {"referencia": referencia, "fragmento": cita, "aporta": ["mencion"]}
                mencion = {"id": f"M{indice}", "rol": "candidato", "sujeto": "paciente",
                           "polaridad": opciones.get("polaridad", "afirmada"), "valor": valor,
                           "evidencias": [evidencia]}
                if "fecha_hecho" in opciones:
                    mencion["fecha_hecho"] = opciones["fecha_hecho"]
                    evidencia["aporta"].append("fecha_hecho")
                if "fecha_documento" in opciones:
                    evidencia["fecha_documento"] = opciones["fecha_documento"]
                menciones.append(mencion)
            contenido = {
                "variable_id": variable, "desenlace_busqueda": "interrumpida" if parcial else "terminada",
                "bloques_parciales": [b["referencia"] for b in bloques] if parcial else [],
                "bloques_evaluados": [] if parcial else [b["referencia"] for b in bloques],
                "menciones": "inválidas" if variable == malformada else menciones,
                "relaciones": relaciones if len(menciones) > 1 else [],
                "motivo_contextual": motivo,
            }
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}

        self.ollama.respuesta = respuesta
        texto = "\n".join(dict.fromkeys(texto for casos in datos.values() for texto, _, _ in casos))
        subida = await self.client.post(
            "/api/executions/uploads",
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": list(datos)})},
            files={"files": ("sintetico.pdf", pdf_sintetico(texto), "application/pdf")},
        )
        self.assertEqual(subida.status_code, 202, subida.text)
        ruta = subida.headers["location"]
        async with asyncio.timeout(10):
            while (estado := (await self.client.get(ruta)).json())["state"] in ("recibida", "en_curso"):
                await asyncio.sleep(.01)
        self.assertIn(estado["state"], ("completada", "completada_con_incidencias"), estado)
        resultado = await self.client.get(ruta + "/result")
        revision = await self.client.get(ruta + "/review")
        self.assertEqual(resultado.status_code, 200, resultado.text)
        self.assertEqual(revision.status_code, 200, revision.text)
        self.assertEqual((await self.client.delete(ruta)).status_code, 204)
        return {campo["id"]: campo for campo in resultado.json()["fields"]}, revision.json()

    def comprobar_abstencion(self, campo, *citas):
        self.assertIsNone(campo["value"])
        self.assertIsNone(campo["displayValue"])
        self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
        self.assertEqual(campo["preparationState"], "pendiente")
        self.assertEqual([e["fragmento"] for e in campo["evidence"]], list(citas))
        for evidencia in campo["evidence"]:
            self.assertEqual((evidencia["documento_id"], evidencia["pagina"]), ("D1", 1))
            self.assertTrue(evidencia["bloque_id"])

    async def test_cinco_reproducciones_originales(self):
        for nombre, campo, cita, valor, polaridad in AUDITORIA:
            with self.subTest(caso=nombre):
                campos, _ = await self.ejecutar({campo: [(cita, valor, {"polaridad": polaridad})]})
                self.assertEqual(list(campos), [campo])
                self.comprobar_abstencion(campos[campo], cita)
                mencion, = campos[campo]["clinicalResults"][0]["mentions"]
                self.assertEqual(mencion["role"], "contextual")
                self.assertIsNone(mencion["value"])

    async def test_alternativa_degradada_no_promueve_otra_con_cobertura_completa_o_parcial(self):
        acreditada = "Fenotipo DPYD del paciente: metabolizador rápido."
        incompatible = "Fenotipo DPYD del paciente: metabolizador normal."
        for parcial in (False, True):
            with self.subTest(parcial=parcial):
                campos, _ = await self.ejecutar({DPYD: [
                    (acreditada, "metabolizador rápido", {}),
                    (incompatible, "metabolizador intermedio", {}),
                ]}, parcial=parcial, relaciones=[{
                    "primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion",
                }], motivo=" ")
                self.comprobar_abstencion(campos[DPYD], acreditada, incompatible)
                clinico, = campos[DPYD]["clinicalResults"]
                self.assertEqual([m["role"] for m in clinico["mentions"]], ["candidato", "contextual"])
                self.assertEqual(clinico["coverage"]["outcome"], "interrumpida" if parcial else "terminada")
                self.assertEqual([r["kind"] for r in clinico["relations"]], ["incierta"])

    async def test_fin_activo_y_cierres_con_r7(self):
        motivo = ("La toxicidad fue el motivo del fin definitivo del curso sin completar.", "Toxicidad", {})
        for texto, valor, polaridad, preparado, condicion in (
            (AUDITORIA[-1][2], "No", "afirmada", None, "no_evaluable"),
            (AUDITORIA[-1][2], "curso completado", "negada", None, "no_evaluable"),
            ("Quimioterapia en pausa temporal.", "No", "afirmada", None, "no_evaluable"),
            ("Está previsto completar el curso de quimioterapia.", "Sí", "afirmada", None, "no_evaluable"),
            ("El curso de quimioterapia terminó definitivamente sin completarse.", "No", "afirmada", 0, "cumplida"),
            ("Se suspendió definitivamente la quimioterapia sin completarla.", "curso completado", "negada", 0, "cumplida"),
            ("El paciente completó todo el curso de quimioterapia.", "Sí", "afirmada", 1, "incumplida"),
        ):
            with self.subTest(texto=texto, valor=valor):
                campos, revision = await self.ejecutar({
                    FIN: [(texto, valor, {"polaridad": polaridad})], MOTIVO: [motivo],
                })
                self.assertEqual(campos[FIN]["value"], preparado)
                campo = next(c for c in revision["fields"] if c["fieldId"] == MOTIVO)
                self.assertEqual(campo["visibility"]["condition"]["state"], condicion)
                self.assertEqual(revision["reviewedSet"]["assignments"], [])

    async def test_fecha_del_hecho_equivalente_o_incompatible_con_la_cita(self):
        texto = "Último seguimiento de primera línea el 2025-04-03."
        for expresion, valor, esperado in (
            ("2025-04-03", "03/04/2025", "03/04/2025"),
            ("3/4/2025", "03/04/2025", "03/04/2025"),
            ("2025-04-03", "04/04/2025", None),
            ("2025-04-04", "03/04/2025", None),
            ("fecha no acreditada", "03/04/2025", None),
        ):
            with self.subTest(expresion=expresion, valor=valor):
                campos, _ = await self.ejecutar({SEGUIMIENTO: [
                    (texto, valor, {"fecha_hecho": {"expresion": expresion, "precision": "dia"}}),
                ]})
                self.assertEqual(campos[SEGUIMIENTO]["value"], esperado)
                if esperado is None:
                    self.comprobar_abstencion(campos[SEGUIMIENTO], texto)

    async def test_propuesta_malformada_aislada_de_otro_positivo(self):
        campos, _ = await self.ejecutar({
            DPYD: [("Fenotipo DPYD confirmado: metabolizador ultrarrápido.", "metabolizador ultrarrápido", {})],
            SEGUIMIENTO: [("Último seguimiento de la primera línea el 3/4/2025.", "03/04/2025", {})],
        }, malformada=DPYD)
        self.comprobar_abstencion(campos[DPYD])
        self.assertEqual(campos[SEGUIMIENTO]["value"], "03/04/2025")

    async def test_fenotipo_explicito_y_contexto_omitido(self):
        for texto, cita, valor, esperado in (
            ("Fenotipo DPYD confirmado: metabolizador rápido.", None, "metabolizador rápido", "metabolizador rápido"),
            ("Informe de su madre: Fenotipo DPYD: normal.", "Fenotipo DPYD: normal.", "normal", None),
            ("Se sospecha: Fenotipo DPYD: normal.", "Fenotipo DPYD: normal.", "normal", None),
            ("Se descartó: Fenotipo DPYD: normal.", "Fenotipo DPYD: normal.", "normal", None),
            ("Fenotipo DPYD: metabolizador intermedio inferido por genotipo.", None,
             "metabolizador intermedio inferido por genotipo", None),
            ("Fenotipo DPYD: metabolizador normal o intermedio.", "Fenotipo DPYD: metabolizador normal",
             "metabolizador normal", None),
        ):
            with self.subTest(texto=texto):
                campos, _ = await self.ejecutar({DPYD: [(texto, valor, {"cita": cita or texto})]})
                self.assertEqual(campos[DPYD]["value"], esperado)
                if esperado is None:
                    self.comprobar_abstencion(campos[DPYD], cita or texto)

    async def test_fecha_literal_del_hecho_frente_a_fecha_del_informe(self):
        fecha = {"expresion": "2025-04-04", "precision": "dia"}
        for texto, valor, esperado in (
            ("Último seguimiento de primera línea el 3 de abril de 2025.", "03/04/2025", "03/04/2025"),
            ("Último seguimiento de primera línea el 3 de abril de 2025.", "04/04/2025", None),
            ("Último seguimiento de primera línea el 5 de abril de 2025.", "05/04/2025", None),
            ("Último seguimiento de primera línea; informe del 4/4/2025.", "04/04/2025", None),
            ("Último seguimiento de primera línea el 3/4/2025 o el 4/4/2025.", "03/04/2025", None),
        ):
            with self.subTest(texto=texto, valor=valor):
                campos, _ = await self.ejecutar({SEGUIMIENTO: [(texto, valor, {"fecha_documento": fecha})]})
                self.assertEqual(campos[SEGUIMIENTO]["value"], esperado)
                if esperado is None:
                    self.comprobar_abstencion(campos[SEGUIMIENTO], texto)

    async def test_calificadores_dentro_del_valor_literal(self):
        esquema = "linea_qt_2"
        for campo, cita, valor in (
            (DPYD, "Fenotipo DPYD: metabolizador normal de su madre.", "metabolizador normal de su madre"),
            (esquema, "Segunda línea: esquema FOLFOX programado.", "FOLFOX programado"),
            (esquema, "Segunda línea: esquema FOLFOX prescrito.", "FOLFOX prescrito"),
            (esquema, "Segunda línea: esquema FOLFOX de su hermano.", "FOLFOX de su hermano"),
        ):
            with self.subTest(campo=campo, valor=valor):
                campos, _ = await self.ejecutar({campo: [(cita, valor, {})]})
                self.comprobar_abstencion(campos[campo], cita)

    async def test_cinco_hechos_por_linea(self):
        for ordinal, nombre in enumerate(("primera", "segunda", "tercera"), 1):
            linea = f"{nombre} línea"
            seguimiento = SEGUIMIENTO if ordinal == 1 else f"{SEGUIMIENTO}_{ordinal}"
            casos = (
                (f"linea_qt_{ordinal}", f"Se administró Esquema Bruma como {linea}.", "Esquema Bruma",
                 f"Se prevé administrar Esquema Bruma como {linea}."),
                (f"ciclos_qt_{ordinal}", f"En la {linea} se administraron siete ciclos.", "siete ciclos",
                 f"En la {linea} se planearon siete ciclos."),
                (f"inicio_qt_linea_{ordinal}", f"Inicio efectivo de {linea} el 5/4/2025.", "05/04/2025",
                 f"Inicio previsto de {linea} el 5/4/2025."),
                (f"fecha_progresion_linea_{ordinal}", f"Progresión de {linea} el 6/4/2025.", "06/04/2025",
                 f"Sospecha de progresión de {linea} el 6/4/2025."),
                (seguimiento, f"Último seguimiento de {linea} el 7/4/2025.", "07/04/2025",
                 f"Inicio efectivo de {linea} el 7/4/2025."),
            )
            for id_, texto, valor, incompatible in casos:
                with self.subTest(campo=id_):
                    campos, _ = await self.ejecutar({id_: [(texto, valor, {})]})
                    # Las fechas de líneas distintas de 367 están sujetas a R4–R6.
                    self.assertEqual(campos[id_]["clinicalState"], "respaldado")
                    mencion, = campos[id_]["clinicalResults"][0]["mentions"]
                    self.assertEqual(mencion["evidence"][0]["fragmento"], texto)
                    campos, _ = await self.ejecutar({id_: [(incompatible, valor, {})]})
                    self.comprobar_abstencion(campos[id_], incompatible)

    async def test_recuento_no_cuantificado_no_acredita_ciclos_recibidos(self):
        texto = "En la primera línea se administraron varios ciclos."
        campos, _ = await self.ejecutar({"ciclos_qt_1": [(texto, "varios ciclos", {})]})
        self.comprobar_abstencion(campos["ciclos_qt_1"], texto)
