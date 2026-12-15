"""Recorrido de la #103 por FastAPI y el adaptador Ollama, con dobles sin red."""

import asyncio
import json
from contextlib import asynccontextmanager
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
from tests.fixtures.lote_103.casos import (
    CIRUGIA, QUIMIOTERAPIA, QUIMIOTERAPIA_NEGADA, SEGUNDA, TERCERA, TOTAL, TOTAL_CLINICO, TRATAMIENTO,
    Muestra, respuesta, total,
)
from tests.test_cu04_ollama import HOST, OllamaDoble
from tests.test_cu04_upload import pdf_sintetico

FIXTURE_362 = Path(__file__).parent / "fixtures" / "lote_103" / "362.json"
LOTE = Path(__file__).parents[1] / "config" / "lotes" / "103-segunda-tercera-linea-qt.json"
MUESTRAS = (*SEGUNDA, *TERCERA)
CAMPOS = tuple(muestra.campo for muestra in MUESTRAS)
TEXTOS = (*SEGUNDA[:2], *TERCERA[:2])
ESTADOS_FINALES = ("completada", "completada_con_incidencias")


class Lote103Test(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def perfil(self, *, con_total=False):
        with TemporaryDirectory(prefix="cu04-103-") as directory:
            root = Path(directory)
            lotes = root / "lotes"
            lotes.mkdir()
            # Sin el lote, la prueba de catálogo observa el piloto de base.
            if LOTE.is_file():
                copyfile(LOTE, lotes / LOTE.name)
            if con_total:
                copyfile(FIXTURE_362, lotes / FIXTURE_362.name)
            ollama = OllamaDoble()
            transporte = redcap.RedcapTransport()
            PreferenceFile(root / "settings").save(Preferences(
                inference=InferencePreferences(mode="local", localModel="clinico:8b"),
                redcap=RedcapPreferences(),
            ))
            config_lotes = lotes if any(lotes.iterdir()) else None
            if config_lotes:
                dictionary = load_config(config_lotes, piloto=json.loads(load_fixtures()[CONFIG]))
                destino = replace(redcap.config(transporte, enable_creation=True),
                                  dictionary_ref=dictionary["dictionary_ref"])
            else:
                destino = None
            csv = SyntheticFormat("ficticio", ("actualizacion", "alta"), (("record", "demo_id"),),
                                  tuple((campo, campo) for campo in CAMPOS), ())
            app = create_app(temp_root=root / "runs", settings_root=root / "settings", ollama_transport=ollama, ollama_asistida=False,
                             upload_lots=config_lotes, csv_format=csv, redcap_config=destino)
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url=HOST, headers={"Origin": HOST},
            ) as client:
                session = await client.post("/api/session", headers={"X-CU04-Session": "new"})
                self.assertEqual(session.status_code, 201, session.text)
                client.headers["Authorization"] = "Bearer " + session.json()["token"]
                yield client, ollama, transporte

    async def ejecutar(self, client, ollama, seleccion, muestras, *, extra=(), **opciones):
        ollama.respuesta = lambda payload: respuesta(payload, muestras, **opciones)
        contenido = "\n".join([*(muestra.cita for muestra in muestras), *extra])
        response = await client.post("/api/executions/uploads",
            data={"selection": json.dumps({"singlePatient": True, "fieldIds": seleccion})},
            files={"files": ("lineas-sinteticas.pdf", pdf_sintetico(contenido), "application/pdf")},
        )
        self.assertEqual(response.status_code, 202, response.text)
        url = response.headers["location"]
        async with asyncio.timeout(10):
            while True:
                estado = (await client.get(url)).json()
                if estado["state"] not in ("en_curso", "recibida"):
                    return url, estado
                await asyncio.sleep(.01)

    async def consultar(self, client, url):
        response = await client.get(url)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_catalogo_independiente_y_definiciones(self):
        async with self.perfil() as (client, ollama, _):
            catalogo = await self.consultar(client, "/api/presentation")
            self.assertEqual(catalogo["uploadFieldIds"], [*catalogo["fieldIds"], *CAMPOS, "dosis2", "dosis3"])
            self.assertNotIn(TOTAL, catalogo["uploadFieldIds"])
            _, estado = await self.ejecutar(client, ollama, CAMPOS, MUESTRAS)
            self.assertIn(estado["state"], ESTADOS_FINALES, estado)
            definiciones = [json.loads(chat["messages"][1]["content"])["variable"] for chat in ollama.chats]
            self.assertEqual([variable["id"] for variable in definiciones], list(CAMPOS))
            for variable, muestra in zip(definiciones, MUESTRAS, strict=True):
                with self.subTest(campo=muestra.campo):
                    criterios = variable["criterios"]
                    linea = "segunda línea" if muestra in SEGUNDA else "tercera línea"
                    self.assertIn(linea, criterios["clinical_scope"])
                    self.assertIn(linea, criterios["evidence"])
                    self.assertEqual(criterios["subject"], "paciente")
                    self.assertIn("PDF", criterios["sources"])
                    if muestra.campo.startswith("ciclos_"):
                        self.assertIn("recuento explícito", criterios["clinical_scope"])
                        self.assertIn("efectivamente recibidos", criterios["clinical_scope"])
                        self.assertIn("previstos", criterios["clinical_scope"])

    async def test_seleccion_mixta_procedencia_y_revision_de_los_cuatro_textos(self):
        async with self.perfil(con_total=True) as (client, ollama, destino):
            url, estado = await self.ejecutar(client, ollama, (*CAMPOS, TRATAMIENTO, TOTAL),
                                              (*MUESTRAS, QUIMIOTERAPIA, total(3)))
            self.assertIn(estado["state"], ESTADOS_FINALES, estado)
            resultado = await self.consultar(client, url + "/result")
            campos = {campo["id"]: campo for campo in resultado["fields"]}
            for muestra, fila in zip(MUESTRAS, (369, 370, 371, 372, 373, 375, 376, 377, 378, 379), strict=True):
                with self.subTest(campo=muestra.campo):
                    campo = campos[muestra.campo]
                    self.assertEqual(campo["row"], fila)
                    self.assertEqual(campo["clinicalState"], "respaldado")
                    self.assertEqual(campo["incorporationState"], "pendiente")
                    self.assertEqual(campo["displayValue"], muestra.valor)
                    evidencia, = campo["evidence"]
                    self.assertEqual((evidencia["documento_id"], evidencia["archivo"], evidencia["pagina"], evidencia["fragmento"]),
                                     ("D1", "lineas-sinteticas.pdf", 1, muestra.cita))
                    self.assertTrue(evidencia["bloque_id"])
                    if muestra in TEXTOS:
                        self.assertEqual(campo["preparationState"], "pendiente")
                        self.assertIsNone(campo["editor"]["maxLength"])
                    else:
                        self.assertEqual(campo["preparationState"], "validado")
            self.assertEqual((await client.get(url + "/documents/D1")).status_code, 200)

            for version, muestra in enumerate(TEXTOS):
                decision = await client.post(url + "/review/commands", json={
                    "expectedVersion": version, "fieldId": muestra.campo, "kind": "accept",
                })
                self.assertEqual(decision.status_code, 200, decision.text)
                revision = decision.json()["review"]
                entrada = next(item for item in revision["decisions"] if item["fieldId"] == muestra.campo)
                self.assertEqual(entrada["kind"], "accept")
                self.assertEqual(entrada["value"], {"kind": "text", "value": muestra.valor})
                self.assertTrue(entrada["originalOrigins"])
                self.assertEqual(revision["reviewedSet"]["assignments"], [])

            campo = SEGUNDA[0]
            correccion = "Esquema de revisión ficticio"
            decision = await client.post(url + "/review/commands", json={
                "expectedVersion": 4, "fieldId": campo.campo, "kind": "correct",
                "value": {"kind": "text", "value": correccion},
            })
            self.assertEqual(decision.status_code, 200, decision.text)
            revision = decision.json()["review"]
            entrada = next(item for item in revision["decisions"] if item["fieldId"] == campo.campo)
            self.assertEqual(entrada["value"]["value"], correccion)
            self.assertEqual(entrada["originalValue"]["value"], campo.valor)
            self.assertEqual(revision["reviewedSet"]["assignments"], [])
            self.assertEqual(await self.consultar(client, url + "/result"), resultado)
            for ruta, codigo in (("redcap", "redcap_incompatible_review"), ("csv", "csv_experimental")):
                for operacion in ("alta", "actualizacion"):
                    preview = await client.post(url + f"/{ruta}/preview", json={
                        "expectedVersion": 5, "operation": operacion, "context": {"record": "SYN-103"},
                        "identityConfirmed": True,
                    })
                    self.assertEqual(preview.status_code, 409, preview.text)
                    self.assertEqual(preview.json()["detail"]["code"], codigo)
            descarga = await client.post(url + "/csv/download", json={"previewId": "A" * 32})
            self.assertEqual(descarga.status_code, 409, descarga.text)
            self.assertEqual(descarga.json()["detail"]["code"], "csv_experimental")
            self.assertFalse(destino.writes or destino.creations or destino.read_count)

    async def test_r5_y_r6_con_totales_explicitos_y_antecedentes_desconocidos(self):
        async with self.perfil(con_total=True) as (client, ollama, _):
            for muestras, seleccionar_total, esperado in (
                ((QUIMIOTERAPIA, total(1)), True, ("incumplida", "incumplida")),
                ((QUIMIOTERAPIA, total(2)), True, ("cumplida", "incumplida")),
                ((QUIMIOTERAPIA, total(3)), True, ("cumplida", "cumplida")),
                ((QUIMIOTERAPIA,), True, ("no_evaluable", "no_evaluable")),
                ((QUIMIOTERAPIA, total(3)), False, ("no_evaluable", "no_evaluable")),
                ((CIRUGIA,), True, ("no_evaluable", "no_evaluable")),
                ((QUIMIOTERAPIA_NEGADA,), True, ("incumplida", "incumplida")),
            ):
                with self.subTest(muestras=muestras, seleccionar_total=seleccionar_total):
                    await self.comprobar_dependencias(client, ollama, muestras, seleccionar_total, esperado)

        async with self.perfil() as (client, ollama, _):
            await self.comprobar_dependencias(client, ollama, (QUIMIOTERAPIA, total(3)),
                                              False, ("no_evaluable", "no_evaluable"))

    async def comprobar_dependencias(self, client, ollama, muestras, seleccionar_total, esperado):
        segunda, tercera = SEGUNDA[-1], TERCERA[-1]
        seleccion = [TRATAMIENTO, segunda.campo, tercera.campo]
        if seleccionar_total:
            seleccion.append(TOTAL)
        if not seleccionar_total:
            muestras = tuple(muestra for muestra in muestras if muestra.campo != TOTAL_CLINICO)
            # Incluso si el PDF menciona el total, seleccionar los seguimientos no selecciona 362.
            extra = (total(3).cita,)
        else:
            extra = ()
        previas = len(ollama.chats)
        url, estado = await self.ejecutar(client, ollama, seleccion, (*muestras, segunda, tercera), extra=extra)
        self.assertIn(estado["state"], ESTADOS_FINALES, estado)
        self.assertEqual(len(ollama.chats) - previas, len(seleccion))
        resultado = await self.consultar(client, url + "/result")
        self.assertEqual({campo["id"] for campo in resultado["fields"]}, set(seleccion))
        revision = await self.consultar(client, url + "/review")
        condiciones = {campo["fieldId"]: campo["visibility"]["condition"] for campo in revision["fields"]}
        campos = {campo["id"]: campo for campo in resultado["fields"]}
        for umbral, muestra, estado in zip((2, 3), (segunda, tercera), esperado, strict=True):
            condicion = condiciones[muestra.campo]
            self.assertEqual(condicion["state"], estado)
            self.assertEqual(condicion["expression"], f"[{TRATAMIENTO}(2)] = '1' and [{TOTAL}] >= '{umbral}'")
            if not seleccionar_total:
                operando = next(item for item in condicion["operands"] if item["fieldId"] == TOTAL)
                self.assertEqual((operando["value"], operando["source"]), (None, "desconocida"))
            self.assertEqual(campos[muestra.campo]["displayValue"], muestra.valor)
        self.assertEqual(revision["reviewedSet"]["assignments"], [])
        self.assertEqual((await client.delete(url)).status_code, 204)

    async def test_abstenciones_con_contexto_y_conservacion_de_alternativas(self):
        async with self.perfil() as (client, ollama, _):
            for linea, nombre in ((SEGUNDA, "segunda"), (TERCERA, "tercera")):
                esquema, ciclos, inicio, progresion, seguimiento = linea
                casos = (
                    (esquema, Muestra(esquema.campo, "Tras Alfa se cambió al esquema Delta.", "Delta", rol="contextual"),
                     "El cambio de esquema no documenta el ordinal."),
                    (ciclos, Muestra(ciclos.campo, f"Se prevén 8 ciclos de {nombre} línea.", "8", rol="contextual"),
                     "La planificación no acredita ciclos recibidos."),
                    (ciclos, Muestra(ciclos.campo, f"Recibió varios ciclos de {nombre} línea.", "varios", rol="contextual"),
                     "La mención no da un recuento explícito."),
                    (inicio, Muestra(inicio.campo, f"Inicio de {nombre} línea previsto el 11/01/2025.", "11/01/2025", rol="contextual"),
                     "La programación no acredita inicio efectivo."),
                    (progresion, Muestra(progresion.campo, f"Sospecha de progresión de {nombre} línea el 11/01/2025.",
                                         "11/01/2025", polaridad="sospechada", rol="contextual"),
                     "La progresión no está afirmada."),
                    (seguimiento, Muestra(seguimiento.campo, "Última consulta el 11/01/2025.", "11/01/2025", rol="contextual"),
                     "La consulta no se atribuye al seguimiento de esa línea."),
                    (inicio, Muestra(inicio.campo, f"La madre inició {nombre} línea el 11/01/2025.", "11/01/2025",
                                    sujeto="familiar", rol="contextual"),
                     "La mención no corresponde al paciente."),
                    (inicio, Muestra(inicio.campo, f"Inicio de {nombre} línea en enero de 2025.", "enero de 2025", rol="contextual"),
                     "La fecha del hecho no tiene precisión de día."),
                )
                for campo, mencion, motivo in casos:
                    with self.subTest(cita=mencion.cita):
                        url, estado = await self.ejecutar(client, ollama, [campo.campo], (mencion,), contextual=motivo)
                        self.assertIn(estado["state"], ESTADOS_FINALES, estado)
                        resultado, = (await self.consultar(client, url + "/result"))["fields"]
                        self.assertIsNone(resultado["value"])
                        self.assertIsNone(resultado["displayValue"])
                        self.assertEqual(resultado["clinicalState"], "ambiguo_o_insuficiente")
                        self.assertEqual(resultado["evidence"][0]["fragmento"], mencion.cita)
                        self.assertEqual((await client.delete(url)).status_code, 204)

            registro = Muestra(SEGUNDA[1].campo, "Segunda línea: recibió 7 ciclos de quimioterapia.", "7")
            url, estado = await self.ejecutar(client, ollama, [registro.campo], (SEGUNDA[1], registro), contradiccion=True)
            self.assertIn(estado["state"], ESTADOS_FINALES, estado)
            resultado, = (await self.consultar(client, url + "/result"))["fields"]
            self.assertEqual(resultado["clinicalState"], "contradictorio")
            self.assertIsNone(resultado["displayValue"])
            self.assertEqual([item["fragmento"] for item in resultado["evidence"]], [SEGUNDA[1].cita, registro.cita])

    async def test_cobertura_fechas_invalidas_y_citas_inventadas(self):
        async with self.perfil() as (client, ollama, _):
            for muestra in (SEGUNDA[0], TERCERA[-1]):
                with self.subTest(campo=muestra.campo):
                    url, estado = await self.ejecutar(client, ollama, [muestra.campo], (muestra,), truncada=True)
                    self.assertIn(estado["state"], ESTADOS_FINALES, estado)
                    campo, = (await self.consultar(client, url + "/result"))["fields"]
                    self.assertIsNone(campo["displayValue"])
                    self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
                    self.assertEqual(campo["clinicalResults"][0]["coverage"]["outcome"], "truncada")
                    self.assertEqual(campo["evidence"][0]["fragmento"], muestra.cita)
                    self.assertEqual((await client.delete(url)).status_code, 204)
            invalida = Muestra(SEGUNDA[2].campo, "Segunda línea: inició quimioterapia el 31/02/2025.", "31/02/2025")
            url, estado = await self.ejecutar(client, ollama, [invalida.campo], (invalida,))
            self.assertIn(estado["state"], ESTADOS_FINALES, estado)
            campo, = (await self.consultar(client, url + "/result"))["fields"]
            self.assertEqual(campo["preparationState"], "incompatible")
            self.assertIsNone(campo["displayValue"])
            self.assertEqual((await client.delete(url)).status_code, 204)
            url, estado = await self.ejecutar(client, ollama, [SEGUNDA[0].campo], (SEGUNDA[0],), cita_inventada=True)
            self.assertEqual(estado["state"], "completada_con_incidencias")
            resultado = await self.consultar(client, url + "/result")
            campo, = resultado["fields"]
            self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
            self.assertIsNone(campo["value"])
            self.assertEqual(campo["evidence"], [])
            self.assertEqual([i["code"] for i in resultado["issues"]], ["cita_no_literal"])
