import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from experiments.extraccion_clinica_poc import benchmark_vlm_95 as vlm
from tests.test_cu04_upload import pdf_sintetico


class VisualBenchmarkTest(unittest.TestCase):
    def test_visual_v2_usa_etiquetas_y_conserva_el_esquema_de_bloques(self):
        campo = "tipo_tumor1"

        def enviar(_, payload, timeout):
            datos = json.loads(payload["messages"][-1]["content"])
            self.assertEqual(list(datos), ["variable", "paginas"])
            self.assertEqual(datos["paginas"], ["1"])
            self.assertIn("Clasifica una neoplasia", datos["variable"]["criterios"]["clinical_scope"])
            self.assertIn("Evalúa la evidencia en dos pasos", payload["messages"][0]["content"])
            esquema = payload["format"]["properties"]["propuestas"]
            self.assertEqual(esquema["maxItems"], 1)
            self.assertEqual(esquema["items"]["properties"]["valor"],
                             {"type": "string", "enum": ["Sólido", "Leucemia", "Linfoma"]})
            self.assertEqual(esquema["items"]["properties"]["bloques"],
                             {"type": "array", "items": {"type": "string", "enum": ["1"]},
                              "minItems": 1, "maxItems": 2})
            self.assertEqual(payload["options"], vlm.OPCIONES)
            return {"done": True, "done_reason": "stop",
                    "message": {"content": '{"propuestas":[{"valor":"Sólido","bloques":["1"]}]}'}}

        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "s.pdf"
            pdf.write_bytes(pdf_sintetico("Tipo de tumor: Sólido."))
            casos = [{"id": "s", "pdfs": [pdf], "referencia": {campo: {"positivos": [1]}}}]
            reglas, _ = vlm.definiciones("94", [campo], perfil_visual="v2")
            agregado, _ = vlm.clinico(casos, reglas, {}, enviar, experimental=False, perfil_visual="v2")
        self.assertEqual(agregado["total"]["tp"], 1)

    def test_clinico_envia_solo_imagen_y_puntua_la_pagina(self):
        def transporte(path, payload, timeout):
            self.assertEqual(path, "/api/chat")
            mensaje = payload["messages"][-1]
            self.assertNotIn("REFERENCIA_PRIVADA", json.dumps(payload))
            self.assertNotIn("Paciente mujer", mensaje["content"])
            self.assertTrue(base64.b64decode(mensaje["images"][0]).startswith(b"\x89PNG"))
            return {"done": True, "done_reason": "stop",
                    "message": {"content": '{"propuestas":[{"valor":2,"paginas":["P1"]}]}'}}

        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "sintetico.pdf"
            pdf.write_bytes(pdf_sintetico("Paciente mujer."))
            ref = {"positivos": [2], "negativos": [1], "respaldo": [
                {"valor": 2, "alternativas": [[["D1", 1, "REFERENCIA_PRIVADA"]]]},
            ]}
            c = {"id": "sint", "pdfs": [pdf], "referencia": {"sexo": ref}}
            definicion = {"id": "sexo", "kind": "radio", "options": {"1": "Hombre", "2": "Mujer"}}
            total, _ = vlm.clinico([c], {"sexo": definicion}, {}, transporte, experimental=True)
        self.assertEqual(total["campos"]["sexo"]["tp"], 1)
        self.assertEqual(total["campos"]["sexo"]["contexto_adecuado"], 1)

    def test_manuscritos_separa_lectura_asociacion_y_fuera_de_la_auditoria(self):
        item = {"id": "p1", "paddle_cajas": [[0.6, 0.6, 0.8, 0.8]], "regiones": [
            {"caja": [0.1, 0.1, 0.4, 0.3], "texto": "42", "etiqueta": "Edad", "estado": "confirmada",
             "paddle_pagina": "4", "paddle_recorte": "42", "recorte": "r1"},
        ]}
        p = {"p1": {"respuesta": {"regiones": [
            {"caja": [0.1, 0.1, 0.4, 0.3], "texto": "42", "etiqueta": "Peso", "estado": "literal"},
            {"caja": [0.6, 0.6, 0.8, 0.8], "texto": "3", "etiqueta": "", "estado": "literal"},
        ]}, "error": None}}
        informe, _ = vlm.puntuar_manuscritos("paginas", [item], p)
        self.assertEqual(informe["localizadas"], 1)
        self.assertEqual(informe["aciertos_literales"], 1)
        self.assertEqual(informe["asociaciones_correctas"], 0)
        self.assertEqual(informe["fuera_de_referencia"], 1)
        self.assertEqual(informe["aciertos_nuevos"], 1)
        self.assertEqual(informe["paddle_localizacion_evaluable"], 1)
        self.assertEqual(informe["paddle_localizadas"], 0)

    def test_transporte_bloquea_imagen_si_la_nube_esta_activa(self):
        runtime = {"modelo": vlm.MODELO, "digest": "esperado"}
        with patch.object(vlm, "_transportar", return_value={"cloud": {"disabled": False}}) as transporte:
            with self.assertRaises(vlm.ErrorOllama):
                vlm.transporte_local(runtime)("/api/chat", {"messages": [{"images": ["sintetica"]}]}, 10)
        transporte.assert_called_once_with("/api/status", None, 2)

    def test_inferencia_ciega_de_recorte_y_puntuacion_separada(self):
        def enviar(path, payload, timeout):
            self.assertEqual(path, "/api/chat")
            mensaje = payload["messages"][-1]
            instrucciones, esquema = mensaje["content"].split("\nEsquema de respuesta:\n")
            self.assertIn("recorte", instrucciones)
            self.assertIn("literal", instrucciones)
            self.assertEqual(json.loads(esquema), payload["format"])
            self.assertEqual(len(mensaje["images"]), 1)
            return {"done": True, "done_reason": "stop",
                    "message": {"content": '{"texto":"42","estado":"literal"}'}}

        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            path = raiz / "ciego.png"
            with pymupdf.open(stream=pdf_sintetico("42")) as pdf:
                pdf[0].get_pixmap().save(path)
            resultados = vlm.manuscritos("recortes", [("r", path)], {}, enviar)
            self.assertEqual(resultados["r"]["respuesta"]["texto"], "42")
            predicciones = raiz / "pred.json"
            clave = raiz / "clave.json"
            clave.write_text(json.dumps({"paginas": [{"id": "p", "regiones": [
                {"recorte": "r", "texto": "42", "estado": "confirmada", "paddle_recorte": ""}]}]}))
            predicciones.write_text(json.dumps({"tarea": "recortes", "runtime": {}, "latencia": {},
                                                "clave_sha256": vlm.sha(clave), "resultados": resultados}))
            salida = raiz / "salida"
            with patch.object(vlm, "_transportar", side_effect=AssertionError("Se intentó inferir al puntuar")):
                self.assertEqual(vlm.main(["puntuar-manuscritos", "--clave", str(clave), "--predicciones",
                                           str(predicciones), "--salida", str(salida)]), 0)
            agregado = json.loads((salida / "agregado.json").read_text())
            self.assertEqual((agregado["aciertos_nuevos"], agregado["vlm_f1_literal"]), (1, 1))

    def test_manuscritos_clasifica_rechazos_sin_guardar_contenido_crudo(self):
        respuestas = iter([
            ("stop", "TEXTO_FICTICIO_DE_CONTROL"),
            ("stop", '{"texto":"TEXTO_FICTICIO_DE_CONTROL"}'),
            ("stop", '{"texto":"TEXTO_FICTICIO_DE_CONTROL","estado":"abstencion"}'),
            ("length", '{"texto":'),
        ])

        def enviar(_, payload, timeout):
            motivo, contenido = next(respuestas)
            return {"done": True, "done_reason": motivo, "message": {"content": contenido}}

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sintetico.png"
            with pymupdf.open(stream=pdf_sintetico("42")) as pdf:
                pdf[0].get_pixmap().save(path)
            salida = vlm.manuscritos("recortes", [(str(i), path) for i in range(4)], {}, enviar)
            pagina = vlm.manuscritos("paginas", [("pagina", path)], {}, lambda *_: {
                "done": True, "done_reason": "stop", "message": {"content": json.dumps({"regiones": [
                    {"texto": "42", "estado": "literal", "etiqueta": "", "caja": [.8, .2, .4, .5]},
                ]})},
            })
        self.assertEqual([x["inferencia"]["motivo_rechazo"] for x in salida.values()],
                         ["json_invalido", "esquema", "estado_texto", "limite_salida"])
        self.assertEqual(pagina["pagina"]["inferencia"]["motivo_rechazo"], "caja")
        self.assertNotIn("TEXTO_FICTICIO_DE_CONTROL", json.dumps(salida))

    def test_truncamiento_o_salida_malformada_no_cuentan_como_abstencion_clinica(self):
        ref = {"positivos": [], "abstencion_esperada": True}
        definiciones = {"sexo": {"kind": "radio", "options": {"1": "Hombre"}}}
        respuestas = iter([
            {"done": True, "done_reason": "length", "message": {"content": '{"propuestas":[]}'}},
            {"done": True, "done_reason": "stop", "message": {"content": '{"propuestas":[{"valor":"Hombre"}]}'}},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "s.pdf"
            pdf.write_bytes(pdf_sintetico("Texto ficticio."))
            casos = [{"id": str(i), "pdfs": [pdf], "referencia": {"sexo": ref}} for i in range(2)]
            agregado, _ = vlm.clinico(casos, definiciones, {}, lambda *_: next(respuestas), experimental=True)
        total = agregado["total"]
        self.assertEqual((total.get("abstencion_correcta", 0), total["fallo_ejecucion"], total["fallo_formato"]), (0, 1, 1))

    def test_comparacion_clinica_carga_la_base_y_proyecta_bloques_de_ambos_brazos(self):
        campo = "tipo_tumor1"
        ids = [f"sintetico-{i}" for i in range(11)]
        ref = {"positivos": [1], "respaldo": [{"valor": 1, "alternativas": [[["D1", 1, "B1"]]]}]}
        digest = "ficticio"

        def enviar(_, payload, timeout):
            datos = json.loads(payload["messages"][-1]["content"])
            propuestas = [{"valor": 1, "paginas": ["P1"]}] if datos["campo"]["id"] == campo else []
            return {"done": True, "done_reason": "stop",
                    "message": {"content": json.dumps({"propuestas": propuestas})}}

        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pdf = raiz / "s.pdf"
            pdf.write_bytes(pdf_sintetico("Tipo de tumor: Sólido."))
            manifiesto = raiz / "m.json"
            vlm.web.guardar_json(manifiesto, {"casos": [
                {"id": id_, "pdfs": [pdf.name], "referencia": {campo: ref}} for id_ in ids]})
            progreso = raiz / "progreso-privado.json"
            respaldo = {"documento_id": "D1", "pagina": 1, "bloque_id": "B1"}
            vlm.web.guardar_json(progreso, {"firma": {
                "digest": digest, "manifiesto_sha256": vlm.sha(manifiesto), "casos": ids,
                "campos": list(vlm.web.FIELDS), "experimento": "definiciones-v2",
                "pdf_sha256": [[vlm.sha(pdf)] for _ in ids]}, "casos": [
                {"caso": id_, "resultado": {"fields": [
                    {"id": campo, "suggestions": [{"value": 1, "evidence": [respaldo]}]}]},
                 "puntuaciones": {k: {} for k in vlm.web.FIELDS}, "inferencias": [], "segundos": 1}
                for id_ in ids]})
            salida = raiz / "salida"
            with patch.object(vlm, "runtime_local", return_value={"digest": digest}), patch.object(
                vlm, "_transportar", side_effect=enviar
            ), patch.object(vlm, "transporte_local", return_value=enviar), patch.object(
                vlm, "memoria_residente", return_value=[]
            ), patch.object(vlm.shutil, "which", return_value=None):
                self.assertEqual(vlm.main(["clinico", "--corpus", "94", "--manifiesto", str(manifiesto),
                                           "--base-ocr", tmp, "--hardware", "doble", "--salida", str(salida)]), 0)
            agregado = vlm.leer(salida / "agregado.json")
            for brazo in ("vlm", "ocr_llm"):
                self.assertEqual(agregado[brazo]["campos"][campo]["contexto_adecuado"], 11)
