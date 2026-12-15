import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.extraccion_clinica_poc import completar_web_94 as completar


class CompletarWeb94Test(unittest.TestCase):
    def test_compara_corpus_completo_por_campo_sin_contactar_ollama(self):
        web = completar.web
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            origen, restantes, salida = (raiz / n for n in ("origen", "restantes", "salida"))
            ids = [f"sintetico-{i}" for i in range(11)]
            tumor = web.FIELDS[0]
            casos = [{"id": id_, "pdfs": ["no-se-lee.pdf"], "referencia": {
                campo: {"positivos": [1] if campo == tumor else []} for campo in web.FIELDS
            }} for id_ in ids]
            manifiesto = raiz / "manifest.json"
            web.guardar_json(manifiesto, {"casos": casos, "baseline_manual": {
                "casos": {id_: {"tp": 1, "fp": 0, "fn": 0} for id_ in ids},
                "campos": {campo: {"tp": 11 if campo == tumor else 0, "fp": 0, "fn": 0} for campo in web.FIELDS},
            }})
            firma = {"experimento": "definiciones-v2", "campos": list(web.FIELDS),
                     "manifiesto_sha256": hashlib.sha256(manifiesto.read_bytes()).hexdigest()}
            for dir_, seleccion in ((origen, ids[:5]), (restantes, ids[5:])):
                dir_.mkdir(mode=0o700)
                resultados = [{"caso": id_, "segundos": 1, "inferencias": [], "puntuaciones": {
                    campo: {} for campo in web.FIELDS}, "resultado": {"fields": [
                        {"id": campo, "suggestions": [{"value": 1, "evidence": []}] if campo == tumor else []}
                        for campo in web.FIELDS]}} for id_ in seleccion]
                web.guardar_json(dir_ / "progreso-privado.json", {
                    "firma": {**firma, "casos": seleccion, "pdf_sha256": [["hash"]] * len(seleccion)},
                    "casos": resultados,
                })
            with patch.object(web, "_transportar", side_effect=AssertionError("Ollama no debe consultarse")), \
                 patch.object(web, "main", side_effect=AssertionError("No debe inferir")), \
                 patch("sys.argv", ["completar", "--solo-guardados", "--manifiesto", str(manifiesto),
                                    "--reutilizar", str(origen), "--restantes", str(restantes), "--salida", str(salida)]):
                self.assertEqual(completar.main(), 0)
            resultado = completar.leer(salida / "agregado.json")
            self.assertEqual(resultado["campos"][tumor]["tp"], 11)
            self.assertEqual(resultado["comparacion_manual"]["campos"][tumor]["delta"], {"tp": 0, "fp": 0, "fn": 0})
            self.assertEqual((resultado["casos_reutilizados"], resultado["casos_nuevos"]), (5, 6))

    def test_importa_un_caso_no_contiguo_y_solo_ejecuta_el_pendiente(self):
        web = completar.web
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            origen, restantes, salida = (raiz / n for n in ("origen", "restantes", "salida"))
            origen.mkdir(mode=0o700)
            pdf = raiz / "fixture.pdf"
            pdf.write_bytes(b"fixture sintetica")
            manifiesto = raiz / "manifest.json"
            casos = [{"id": id_, "pdfs": [pdf.name], "referencia": {}}
                     for id_ in ("pendiente", "previo")]
            web.guardar_json(manifiesto, {"casos": casos, "baseline_manual": {"casos": {}, "campos": {}}})
            hash_pdf = hashlib.sha256(pdf.read_bytes()).hexdigest()
            firma = {"commit": "commit-sintetico", "codigo_sha256": "codigo-sintetico",
                     "experimento": "definiciones-v2", "presupuesto_thinking": None,
                     "ollama": "version", "modelo": "modelo-sintetico", "digest": "digest",
                     "campos": list(web.FIELDS), "manifiesto_sha256": hashlib.sha256(manifiesto.read_bytes()).hexdigest()}

            def guardar(dir_, id_):
                web.guardar_json(dir_ / "progreso-privado.json", {
                    "firma": {**firma, "casos": [id_], "pdf_sha256": [[hash_pdf]]},
                    "casos": [{"caso": id_, "resultado": None, "segundos": 1, "inferencias": [],
                               "puntuaciones": {campo: {"fallo_ejecucion": 1} for campo in web.FIELDS}}],
                })

            guardar(origen, "previo")

            def ejecutar(argv):
                self.assertEqual(argv[argv.index("--caso") + 1:], ["pendiente"])
                restantes.mkdir(mode=0o700)
                guardar(restantes, "pendiente")

            respuesta = {"/api/version": {"version": "version"},
                         "/api/tags": {"models": [{"name": "modelo-sintetico", "digest": "digest"}]}}
            with patch.object(completar, "codigo_sha256", return_value="codigo-sintetico"), \
                 patch.object(completar.subprocess, "check_output", return_value="commit-sintetico"), \
                 patch.object(web, "_transportar", side_effect=lambda path, *_: respuesta[path]), \
                 patch.object(web, "main", side_effect=ejecutar), \
                 patch("sys.argv", ["completar", "--manifiesto", str(manifiesto), "--reutilizar", str(origen),
                                    "--salida", str(salida), "--restantes", str(restantes)]):
                self.assertEqual(completar.main(), 0)
            resultado = completar.leer(salida / "agregado.json")
            self.assertEqual((resultado["casos"], resultado["casos_reutilizados"], resultado["casos_nuevos"]), (2, 1, 1))
            combinado = completar.leer(salida / "progreso-privado.json")
            self.assertEqual([caso["caso"] for caso in combinado["casos"]], ["pendiente", "previo"])
            with self.assertRaises(ValueError):
                completar.verificar_progreso(combinado, {**firma, "digest": "otro"}, {
                    "pendiente": [hash_pdf], "previo": [hash_pdf],
                })
