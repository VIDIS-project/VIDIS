"""Verifica el lanzador y el corpus de desarrollo sin red."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments.extraccion_clinica_poc import benchmark_ollama as benchmark


class LanzadorTest(unittest.TestCase):
    def test_seleccion_individual_y_consulta_no_sobrescriben(self):
        modelo = benchmark.MODELOS[1]
        with TemporaryDirectory() as carpeta, redirect_stdout(StringIO()) as terminal:
            salida = Path(carpeta) / "nuevo"
            evaluar = {"motor": modelo, "casos": [3, 0, 0], "segundos": 1.5, "solicitudes": [],
                       "errores_ejecucion": [], "resultados": [
                           {"caso": "DEV70_plan", "variable": "kappa", "no_evaluable": None, "cobertura": "terminada",
                            "aciertos": {"estado": True}, "codigos": [], "omisiones": [],
                            "errores_semanticos": [], "discrepancias_evaluador": []},
                       ]}
            with (patch.object(benchmark, "ClienteOllama") as cliente,
                  patch.object(benchmark, "_transportar", return_value={"version": "doble"}),
                  patch.object(benchmark, "gpu", return_value={}),
                  patch.object(benchmark, "evaluar_modelo", return_value=evaluar) as motor):
                cliente.return_value.modelos.return_value = [modelo]
                args = ["--conjunto", "desarrollo", "--modelo", modelo, "--salida", str(salida)]
                benchmark.main(args)
                self.assertEqual(motor.call_args.args[0], modelo)
                self.assertEqual(len(motor.call_args.args[1]), 3)
                detalle = salida / "detalle.json"
                agregado = salida / "agregado.json"
                original = detalle.read_bytes(), agregado.read_bytes()
                self.assertEqual(json.loads(original[1])["motores"][0]["calidad"]["estado"],
                                 {"aciertos": 1, "total": 1})
                with self.assertRaises(SystemExit):
                    benchmark.main(args)
                motor.assert_called_once()
            with (patch.object(benchmark, "_transportar", side_effect=AssertionError("sin red")),
                  patch.object(benchmark, "ClienteOllama", side_effect=AssertionError("sin cliente"))):
                benchmark.main(["--consultar", str(salida)])
            self.assertEqual((detalle.read_bytes(), agregado.read_bytes()), original)
            self.assertIn(modelo, terminal.getvalue())
