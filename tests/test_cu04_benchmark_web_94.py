import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from experiments.extraccion_clinica_poc import benchmark_web_94 as web
from experiments.extraccion_clinica_poc.benchmark_web_94 import (
    FIELDS, cargar_progreso, comparar, evaluar, guardar_json, puntuar, seleccion,
)
from src.cu04.definiciones_asistidas import INSTRUCCIONES, INSTRUCCIONES_V2, configurar
from src.cu04.web.temporaries import exclusive_root
from tests.test_cu04_ollama import OllamaDoble
from tests.test_cu04_upload import pdf_sintetico


class BenchmarkWeb94Test(unittest.IsolatedAsyncioTestCase):
    def test_manifiesto_experimental_sintetico_se_valida_sin_ollama(self):
        raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (raiz / "sintetico.pdf").write_bytes(pdf_sintetico("Paciente mujer."))
        # A minimal, fully synthetic manifest keeps this unit test independent
        # from excluded historical case-level evaluation reports.
        datos = {"version": 1, "casos": [{"id": "caso-sintetico", "pdfs": ["sintetico.pdf"],
                  "referencia": {"sexo": {"positivos": [2]}}}]}
        manifiesto = raiz / "manifiesto.json"
        guardar_json(manifiesto, datos)
        args = ["--catalogo-experimental", "--manifiesto", str(manifiesto),
                "--validar-manifiesto", "--variable", "sexo"]

        async def huella_web():
            app = web.create_app(temp_root=raiz / "runs", settings_root=raiz / "prefs", upload_lots=web.LOTES,
                                 perfil_asistido="v2")
            async with app.router.lifespan_context(app):
                return app.state.runs.upload_configuration["dictionary_ref"]

        with patch.object(web, "_transportar") as transporte, patch("builtins.print") as imprimir:
            self.assertEqual(web.main(args), 0)
            validacion = json.loads(imprimir.call_args.args[0])
            self.assertEqual(validacion["variables"], ["sexo"])
            self.assertEqual(validacion["casos"], 1)
            self.assertTrue(validacion["catalogo"].startswith("sha256:"))
            self.assertEqual(validacion["catalogo"], asyncio.run(huella_web()))
            with self.assertRaises(SystemExit):
                web.main(args + ["--variable", "campo_inexistente"])
            datos["casos"][0]["referencia"]["sexo"]["positivos"] = ["Mujer"]
            guardar_json(manifiesto, datos)
            with self.assertRaises(SystemExit):
                web.main(args)
            transporte.assert_not_called()

    def test_solo_los_negativos_anotados_penalizan_propuestas_experimentales(self):
        propuesta = {"suggestions": [{"value": valor, "evidence": []} for valor in (0, 1, 2)]}
        puntos = puntuar(propuesta, {"positivos": [], "negativos": [1], "desconocidos": [2]},
                         experimental=True)
        self.assertEqual((puntos["fp"], puntos["propuestas_desconocidas"], puntos["propuestas_sin_anotar"]),
                         (1, 1, 1))
        campo_vacio = {"suggestions": []}
        self.assertEqual(puntuar(campo_vacio, {"positivos": []}, experimental=True)["abstencion_correcta"], 0)
        referencia = {"positivos": [], "abstencion_esperada": True}
        self.assertEqual(puntuar(campo_vacio, referencia, experimental=True)["abstencion_correcta"], 1)
        self.assertEqual(puntuar(campo_vacio, referencia, experimental=True, fallo=True)["abstencion_correcta"], 0)

    async def test_catalogo_v2_puntua_una_fecha_nueva_y_conserva_los_desconocidos(self):
        fecha = "fecha_progresion_linea_1"
        sexo = "sexo"
        doble = OllamaDoble()

        def responder(payload):
            campo = json.loads(payload["messages"][1]["content"])["variable"]["id"]
            valor = {fecha: "03/02/2024", sexo: "Mujer"}[campo]
            return {"done": True, "done_reason": "stop", "message": {
                "content": json.dumps({"propuestas": [{"valor": valor, "bloques": ["1"]}]}),
            }}

        doble.respuesta = responder
        with tempfile.TemporaryDirectory() as carpeta:
            pdf = Path(carpeta) / "sintetico.pdf"
            pdf.write_bytes(pdf_sintetico("Paciente mujer. Recibio FOLFOX en primera linea. "
                                          "Progresion de primera linea el 03/02/2024."))
            casos = [{"id": "sintetico", "pdfs": [pdf], "referencia": {
                fecha: {"positivos": ["3/2/2024"], "respaldo": [
                    {"valor": "3/2/2024", "alternativas": [[["D1", 1, "B1"]]]},
                ]},
                sexo: {"positivos": [], "desconocidos": [2]},
            }}]
            agregado, _ = await evaluar(casos, doble.modelos[0], doble, campos=(fecha, sexo),
                                        experimento="definiciones-v2", catalogo_experimental=True)

        self.assertEqual(list(agregado["campos"]), [sexo, fecha])
        self.assertEqual(agregado["campos"][fecha]["tp"], 1)
        self.assertEqual(agregado["campos"][fecha]["contexto_adecuado"], 1)
        self.assertEqual(agregado["campos"][sexo]["fp"], 0)
        self.assertEqual(agregado["campos"][sexo]["propuestas_desconocidas"], 1)
        self.assertEqual(len(doble.chats), 2)

    async def test_edad_v2_conserva_una_propuesta_valida_si_otra_tiene_formato_incorrecto(self):
        campo = "edad_diagn_stico"
        doble = OllamaDoble()
        valida = {"valor": "62 años", "bloques": ["1"]}
        respuestas = iter([[], [valida], [valida, {"valor": 62, "bloques": ["1"]}]])

        def responder(payload):
            propiedades = payload["format"]["properties"]["propuestas"]["items"]["properties"]
            self.assertEqual(propiedades["valor"], {"type": "string"})
            return {"done": True, "done_reason": "stop", "message": {
                "content": json.dumps({"propuestas": next(respuestas)}),
            }}

        doble.respuesta = responder
        with tempfile.TemporaryDirectory() as carpeta:
            pdf = Path(carpeta) / "sintetico.pdf"
            pdf.write_bytes(pdf_sintetico("Diagnóstico de colon a los 62 años. Recibió FOLFOX para ese tumor."))
            casos = [{"id": str(i), "pdfs": [pdf], "referencia": {}} for i in range(3)]
            _, detalles = await evaluar(casos, doble.modelos[0], doble, campos=(campo,),
                                       experimento="definiciones-v2", catalogo_experimental=True)
        self.assertEqual([d["puntuaciones"][campo]["fallo_formato"] for d in detalles], [0, 0, 1])
        self.assertEqual([[s["value"] for s in d["resultado"]["fields"][0]["suggestions"]]
                          for d in detalles], [[], ["62 años"], ["62 años"]])

    def test_evaluador_se_importa_sin_fcntl(self):
        subprocess.run(
            [sys.executable, "-c",
             "import sys; import src.cu04.web; sys.modules['fcntl'] = None; "
             "from experiments.extraccion_clinica_poc import benchmark_web_94"],
            check=True,
        )

    def test_reanudacion_respeta_el_bloqueo_privado_del_directorio(self):
        raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        pdf = Path(__file__).with_name("fixtures") / "onco_digital_seguimiento.pdf"
        (raiz / "sintetico.pdf").write_bytes(pdf.read_bytes())
        manifiesto = raiz / "manifiesto.json"
        guardar_json(manifiesto, {
            "casos": [{"id": "sintetico", "pdfs": ["sintetico.pdf"], "referencia": {}}],
        })
        salida = raiz / "salida"
        args = ["--manifiesto", str(manifiesto), "--salida", str(salida), "--reanudar"]

        with patch.object(web, "_transportar", return_value={}) as transporte:
            with exclusive_root(salida), self.assertRaises(RuntimeError):
                web.main(args)
            transporte.assert_not_called()
            with self.assertRaises(SystemExit) as error:
                web.main(args)
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(transporte.call_count, 2)

    def test_manifiesto_sintetico_se_puede_seleccionar(self):
        # Selection contract only: no historical evaluation report is needed.
        datos = {"casos": [{"id": "caso-sintetico", "pdfs": ["sintetico.pdf"], "referencia": {}}]}
        [caso], campos = seleccion(datos["casos"], ("caso-sintetico",))
        self.assertEqual(campos, FIELDS)
        self.assertEqual(caso["pdfs"], ["sintetico.pdf"])

    def test_v2_conserva_la_definicion_de_una_variable_de_otro_lote(self):
        datos = {"variable": {"id": "variable_sintetica", "criterios": {"prefix": "Control sintético"}}}
        esperado = {"variable": {"id": "variable_sintetica", "criterios": {"prefix": "Control sintético"}}}

        self.assertEqual(configurar(datos, "Instrucciones generales", "v2"), "Instrucciones generales")
        self.assertEqual(datos, esperado)

    def test_solo_las_dos_referencias_experimentales_en_v2_omiten_la_optimizacion_por_id(self):
        casos = (
            ("tipo_tumor1", None, "Clasifica una neoplasia", "Lee cada negación con su alcance"),
            ("tipo_de_tratamiento1", "cu04/144/fila-342/definicion",
             "Propón cada modalidad por separado", "Comprueba un acto de realización"),
            ("fecha_ultimo_seguimiento_l", "cu04/144/fila-367/definicion",
             "Busca fechas completas vinculadas", "Empieza por los eventos clínicos"),
        )
        base = "Instrucciones generales"
        perfiles = (("original", base), ("v1", INSTRUCCIONES), ("v2", INSTRUCCIONES_V2))
        for campo, experimental, alcance, evidencia_v2 in casos:
            referencias = [None, f"cu04/prueba/{campo}"]
            referencias.extend(ref for _, ref, _, _ in casos if ref is not None)
            for referencia in referencias:
                for perfil, instrucciones in perfiles:
                    with self.subTest(campo=campo, referencia=referencia, perfil=perfil):
                        criterios = {
                            "clinical_scope": "Criterio sintético", "evidence": "Respaldo sintético",
                            "prefix": "Prefijo de prueba", "context_prefix": "Contexto de prueba",
                            "sources": "Bloques de prueba",
                        }
                        datos = {"variable": {"id": campo, "criterios": criterios.copy()}}
                        self.assertEqual(configurar(datos, base, perfil, referencia=referencia), instrucciones)
                        actual = datos["variable"]["criterios"]
                        if perfil == "original" or (perfil == "v2" and experimental and referencia == experimental):
                            self.assertEqual(actual, criterios)
                        else:
                            self.assertIn(alcance, actual["clinical_scope"])
                            self.assertNotEqual(actual["evidence"], criterios["evidence"])
                            self.assertEqual(evidencia_v2 in actual["evidence"], perfil == "v2")
                            self.assertNotIn("prefix", actual)
                            self.assertNotIn("context_prefix", actual)
                            self.assertEqual(actual["sources"], criterios["sources"])

    async def test_conserva_las_nueve_solicitudes_historicas(self):
        # Huellas de instrucciones, entrada y esquema en origin/main (90f0af4), con el PDF sintético.
        esperadas = {
            "baseline": (
                "1a5de2d2837220cd67ccbbcbe0eca86d494e63d2b52176188a45614ee53388be",
                "135b6020a04ae51aad3117306459eaa4e5abc389783d79d73bcb1d4ece03c1ab",
                "1671e3d96426f30ff1672057a681779d8ff35f8384f105e74279615d416a0e3f",
            ),
            "definiciones-v1": (
                "e78d37dceff8bc56151bed0bb063091aa572387f3ed70279acd6f740c2b70ae0",
                "b396f3382212384eeff1b318e358e26bdeec4c500aaa7e1fd77731305c5331d6",
                "28d261cd888759e79b0e952f66338e758a0bfd1bd096d422b861644980ad78b9",
            ),
            "definiciones-v2": (
                "15aac182245b77b52df8759a0da3b38bf41d6546766a137adf3fd3b3dd385b31",
                "bd2be2883be24d68aaa75ff2ae2e41b793bd6025b0dbb8595e72157be552bd6b",
                "ffa7e1c291c30cbf786585c4cdd34cdda64fbf0ab0e2f991fdfef02c730168cd",
            ),
        }
        pdf = Path(__file__).resolve().with_name("fixtures") / "onco_digital_seguimiento.pdf"
        caso = {"id": "sintetico", "pdfs": [pdf], "referencia": {}}
        for perfil, huellas in esperadas.items():
            doble = OllamaDoble()
            doble.respuesta = lambda _: {
                "done": True, "done_reason": "stop", "message": {"content": '{"propuestas":[]}'},
            }
            await evaluar([caso], doble.modelos[0], doble, experimento=perfil)
            for campo, esperada, solicitud in zip(FIELDS, huellas, doble.chats, strict=True):
                with self.subTest(perfil=perfil, campo=campo):
                    instrucciones, entrada = solicitud["messages"]
                    datos = json.loads(entrada["content"])
                    self.assertEqual(datos["variable"]["id"], campo)
                    contenido = [instrucciones["content"], datos, solicitud["format"]]
                    canonico = json.dumps(contenido, sort_keys=True, ensure_ascii=False).encode("utf-8")
                    self.assertEqual(sha256(canonico).hexdigest(), esperada)

    async def test_resultado_visible_se_puntua_sin_confirmacion(self):
        doble = OllamaDoble()

        def responder(payload):
            data = json.loads(payload["messages"][1]["content"])
            self.assertNotIn("positivos", data)
            field = data["variable"]["id"]
            self.assertIn("paginas", data)
            sugerencias = {FIELDS[0]: [{"valor": "Sólido", "bloques": ["1"]}],
                           FIELDS[2]: [{"valor": "12/05/2024", "bloques": ["3"]},
                                       {"valor": "11/05/2024", "bloques": ["3"]}]}
            return {"done": True, "done_reason": "stop", "eval_count": 22,
                    "message": {"content": json.dumps({"propuestas": sugerencias.get(field, [])})}}

        doble.respuesta = responder
        with tempfile.TemporaryDirectory() as carpeta:
            path = Path(carpeta) / "sintetico.pdf"
            path.write_bytes((Path(__file__).parent / "fixtures" / "onco_digital_seguimiento.pdf").read_bytes())
            caso = {"pdfs": [path], "referencia": {
                FIELDS[0]: {"positivos": [1], "respaldo": [{"valor": 1, "alternativas": [[["D1", 1, "B1"]]]}]},
                FIELDS[1]: {"positivos": []},
                FIELDS[2]: {"positivos": [], "excluidos": ["12/05/2024"], "plausibles": ["12/05/2024"],
                            "administrativas": ["11/05/2024"]},
            }}
            agregado, detalles = await evaluar([caso, caso], doble.modelos[0], doble)

        self.assertEqual(len(detalles), 2)
        self.assertEqual(len(doble.chats), 6)
        self.assertEqual(agregado["campos"][FIELDS[0]]["contexto_adecuado"], 2)
        self.assertEqual(agregado["campos"][FIELDS[1]]["abstencion_correcta"], 2)
        fechas = agregado["campos"][FIELDS[2]]
        self.assertEqual((fechas["fp"], fechas["administrativas"], fechas["recall_temporal_plausible"]), (2, 2, 1))
        self.assertEqual(detalles[0]["inferencias"][0]["eval_count"], 22)

    async def test_reanuda_solo_el_caso_pendiente_con_la_variable_elegida(self):
        doble = OllamaDoble()
        doble.respuesta = lambda payload: {
            "done": True, "done_reason": "stop", "message": {"content": '{"propuestas":[]}'},
        }
        campo = FIELDS[1]
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            pdf = Path(__file__).parent / "fixtures" / "onco_digital_seguimiento.pdf"
            casos = [{"id": id_, "pdfs": [pdf], "referencia": {campo: {"positivos": []}}}
                     for id_ in ("a", "b", "c")]
            casos, campos = seleccion(casos, ("b", "c"), (campo,))
            firma = {"modelo": doble.modelos[0], "campos": list(campos)}
            ids = ["b", "c"]
            ruta = raiz / "progreso-privado.json"

            def guardar(detalles):
                guardar_json(ruta, {"firma": firma, "casos": detalles})

            class Interrupcion(Exception):
                pass

            def interrumpir(detalles):
                guardar(detalles)
                raise Interrupcion

            cargar_progreso(raiz, firma, ids, reanudar=False)
            with self.assertRaises(Interrupcion):
                await evaluar(casos, doble.modelos[0], doble, campos=campos, guardar=interrumpir)
            previos = cargar_progreso(raiz, firma, ids, reanudar=True)
            self.assertEqual([caso["caso"] for caso in previos], ["b"])
            with self.assertRaises(ValueError):
                cargar_progreso(raiz, {**firma, "modelo": "otro"}, ids, reanudar=True)
            agregado, detalles = await evaluar(casos, doble.modelos[0], doble, campos=campos,
                                                previos=previos, guardar=guardar)
        self.assertEqual([caso["caso"] for caso in detalles], ["b", "c"])
        self.assertEqual(agregado["campos"][campo]["abstencion_correcta"], 2)
        self.assertEqual(len(doble.chats), 2)
        self.assertTrue(all(json.loads(chat["messages"][1]["content"])["variable"]["id"] == campo
                            for chat in doble.chats))

    def test_comparacion_solo_calcula_deltas_para_referencias_completas(self):
        campo = FIELDS[1]
        baseline = {"casos": {"a": {"tp": 1, "fp": 0, "fn": 0}},
                    "campos": {campo: {"tp": 1, "fp": 0, "fn": 0}}}
        agregado = {"campos": {campo: {"tp": 0, "fp": 0, "fn": 1}}}
        ref = {"positivos": [2], "parcial": True}
        puntuacion = puntuar({"suggestions": [{"value": 3, "evidence": []}]}, ref)
        self.assertEqual((puntuacion["fn"], puntuacion["fp"], puntuacion["propuestas_sin_anotar"]), (1, 0, 1))
        casos = [{"id": "a", "referencia": {campo: ref}}]
        self.assertIsNone(comparar(agregado, [], casos, (campo,), baseline)["campos"][campo]["delta"])
        ref.pop("parcial")
        self.assertEqual(comparar(agregado, [], casos, (campo,), baseline)["campos"][campo]["delta"],
                         {"tp": -1, "fp": 0, "fn": 1})

    def test_un_fallo_no_cuenta_como_abstencion_y_las_omisiones_cuentan(self):
        self.assertEqual(puntuar(None, {"positivos": [1]})["fn"], 1)
        self.assertEqual(puntuar(None, {"positivos": []})["abstencion_correcta"], 0)

    async def test_experimento_solo_modifica_prompt_y_definicion_de_cada_campo(self):
        doble = OllamaDoble()

        def responder(payload):
            datos = json.loads(payload["messages"][1]["content"])
            propuestas = []
            if datos["variable"]["id"] == FIELDS[2]:
                propuestas = [{"valor": fecha, "bloques": ["3"]}
                              for fecha in ("12/05/2024", "11/05/2024")]
            return {"done": True, "done_reason": "stop",
                    "message": {"content": json.dumps({"propuestas": propuestas})}}

        doble.respuesta = responder
        with tempfile.TemporaryDirectory() as carpeta:
            path = Path(carpeta) / "sintetico.pdf"
            path.write_bytes((Path(__file__).parent / "fixtures" / "onco_digital_seguimiento.pdf").read_bytes())
            caso = {"id": "sintetico", "pdfs": [path], "referencia": {}}
            await evaluar([caso], doble.modelos[0], doble)
            _, detalles = await evaluar([caso], doble.modelos[0], doble, experimento="definiciones-v1")

        for campo, antes, despues, llamada in zip(FIELDS, doble.chats[:3], doble.chats[3:],
                                                 detalles[0]["inferencias"], strict=True):
            with self.subTest(campo=campo):
                self.assertEqual({k: v for k, v in antes.items() if k != "messages"},
                                 {k: v for k, v in despues.items() if k != "messages"})
                base, nuevo = (json.loads(item["messages"][1]["content"]) for item in (antes, despues))
                self.assertEqual(base["paginas"], nuevo["paginas"])
                self.assertEqual(nuevo["variable"]["id"], campo)
                self.assertNotEqual(base["variable"]["criterios"].get("clinical_scope"),
                                    nuevo["variable"]["criterios"]["clinical_scope"])
                self.assertNotEqual(antes["messages"][0]["content"], despues["messages"][0]["content"])
                self.assertIn('{"propuestas":[]}', despues["messages"][0]["content"])
                self.assertIn("Ejemplo positivo", nuevo["variable"]["criterios"]["evidence"])
                self.assertIn("Ejemplo negativo", nuevo["variable"]["criterios"]["evidence"])
                self.assertEqual(base["variable"]["criterios"].get("options"),
                                 nuevo["variable"]["criterios"].get("options"))
                self.assertEqual(llamada["variable"], campo)
        fecha = next(campo for campo in detalles[0]["resultado"]["fields"] if campo["id"] == FIELDS[2])
        self.assertEqual([item["value"] for item in fecha["suggestions"]], ["12/05/2024", "11/05/2024"])

    async def test_thinking_solo_cambia_el_interruptor_con_presupuesto_predeterminado(self):
        doble = OllamaDoble()
        doble.detalles["capabilities"] = ["completion", "thinking"]
        doble.respuesta = lambda payload: {
            "done": True, "done_reason": "stop", "eval_count": 40, "eval_duration": 200000000,
            "message": {"content": '{"propuestas":[]}', "thinking": "RAZONAMIENTO_PRIVADO"},
        }
        with tempfile.TemporaryDirectory() as carpeta:
            path = Path(carpeta) / "sintetico.pdf"
            path.write_bytes((Path(__file__).parent / "fixtures" / "onco_digital_seguimiento.pdf").read_bytes())
            caso = {"id": "sintetico", "pdfs": [path], "referencia": {}}
            await evaluar([caso], doble.modelos[0], doble, campos=(FIELDS[0],), experimento="definiciones-v1")
            agregado, detalles = await evaluar([caso], doble.modelos[0], doble, campos=(FIELDS[0],),
                                                experimento="definiciones-v1-thinking")
            await evaluar([caso], doble.modelos[0], doble, campos=(FIELDS[0],),
                          experimento="definiciones-v1-thinking", presupuesto_thinking=4096)
        anterior, thinking, ampliado = doble.chats
        self.assertIs(anterior["think"], False)
        self.assertEqual(thinking, {**anterior, "think": True})
        self.assertEqual(ampliado, {**thinking, "options": {**thinking["options"], "num_predict": 4096}})
        self.assertEqual(agregado["latencia"]["inferencias"]["n"], 1)
        self.assertEqual(detalles[0]["inferencias"][0]["eval_duration"], 200000000)
        self.assertNotIn("RAZONAMIENTO_PRIVADO", str(detalles))

    def test_fecha_provisional_se_puntua_aparte_del_resultado_definitivo(self):
        campo = {"suggestions": [
            {"value": "3/2/2001", "evidence": []},
            {"value": "11/03/2001", "evidence": []},
            {"value": "12/04/2001", "evidence": []},
        ]}
        puntuacion = puntuar(campo, {"plausibles": ["03/02/2001", "11/03/2001"],
                                     "administrativas": ["03/02/2001"],
                                     "exclusion_estricta_manual": True}, fecha=True)
        self.assertEqual((puntuacion["temporales_recuperadas"], puntuacion["temporales_esperadas"]), (2, 2))
        self.assertEqual(puntuacion["administrativas"], 1)
        self.assertEqual(puntuacion["propuestas_excluidas"], 3)
        self.assertEqual((puntuacion["tp"], puntuacion["fp"], puntuacion["fn"]), (0, 0, 0))

    async def test_v2_conserva_el_intercambio_v1_sin_thinking_salvo_el_prompt_y_la_definicion(self):
        doble = OllamaDoble()
        doble.detalles["capabilities"] = ["completion", "thinking"]
        with tempfile.TemporaryDirectory() as carpeta:
            path = Path(carpeta) / "sintetico.pdf"
            path.write_bytes((Path(__file__).parent / "fixtures" / "onco_digital_seguimiento.pdf").read_bytes())
            caso = {"id": "sintetico", "pdfs": [path], "referencia": {}}
            await evaluar([caso], doble.modelos[0], doble, experimento="definiciones-v1")
            await evaluar([caso], doble.modelos[0], doble, experimento="definiciones-v2")
        contrastes = ("negación local", "biopsia diagnóstica", "fecha de creación")
        for anterior, nuevo, contraste in zip(doble.chats[:3], doble.chats[3:], contrastes, strict=True):
            self.assertEqual({k: v for k, v in anterior.items() if k != "messages"},
                             {k: v for k, v in nuevo.items() if k != "messages"})
            self.assertIs(nuevo["think"], False)
            self.assertNotEqual(anterior["messages"][0]["content"], nuevo["messages"][0]["content"])
            antes, despues = (json.loads(p["messages"][1]["content"]) for p in (anterior, nuevo))
            self.assertEqual(antes["paginas"], despues["paginas"])
            self.assertEqual(antes["variable"]["id"], despues["variable"]["id"])
            self.assertIn(contraste, despues["variable"]["criterios"]["evidence"])
