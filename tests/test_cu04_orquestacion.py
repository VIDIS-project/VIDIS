"""Bloqueos y conservación de entregas en la frontera DOC → CLI → RCP."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from src.cu04.__main__ import main
from src.cu04.cli import extraer
from src.cu04.orquestacion import ejecutar


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
PDF = FIXTURES / "onco_digital_seguimiento.pdf"
CONFIG = FIXTURES / "onco_309_342_367.json"
PREFIJO = "src.cu04.orquestacion."


class EjecucionParcialTest(unittest.TestCase):
    def comprobar_entregas(self, paquete, estados, entregas):
        self.assertEqual({e: etapa["estado"] for e, etapa in paquete["resumen"].items()}, estados)
        self.assertEqual({"documental", "clinica", "preparacion", "campos"} & paquete.keys(), entregas)
        for etapa in paquete["resumen"].values():
            if etapa["estado"] != "ejecutada":
                self.assertTrue(etapa["motivo"])
                self.assertTrue(etapa["codigo"])

    def test_entregas_completas_y_progreso(self):
        progreso = []
        paquete = ejecutar([PDF], CONFIG, True, progreso.append).paquete_local()
        self.assertEqual(progreso, ["documental", "clinica", "preparacion"])
        self.comprobar_entregas(paquete, dict.fromkeys(progreso, "ejecutada"),
                                 {"documental", "clinica", "preparacion", "campos"})

    def test_entrada_no_admitida_bloquea_consumidores(self):
        with tempfile.TemporaryDirectory() as temporal:
            vacio = Path(temporal) / "vacio.pdf"
            vacio.touch()
            for pdfs, declaracion, codigo, motivo in (
                ([], {"single_patient": True}, "entrada_no_admitida", "No se proporcionaron archivos PDF"),
                ([PDF], {}, "entrada_no_admitida", "Falta declaración de paciente único"),
                ([PDF], {"single_patient": False}, "entrada_no_admitida", "La entrada declara varios pacientes"),
            ):
                with (
                    self.subTest(pdfs=pdfs, declaracion=declaracion),
                    patch(PREFIJO + "extraer") as clinica,
                    patch(PREFIJO + "preparar") as preparacion,
                ):
                    progreso = []
                    paquete = ejecutar(pdfs, CONFIG, informar=progreso.append, **declaracion).paquete_local()
                    clinica.assert_not_called()
                    preparacion.assert_not_called()
                    self.assertEqual(progreso, ["documental"])
                    self.comprobar_entregas(paquete, {
                        "documental": "ejecutada", "clinica": "bloqueada", "preparacion": "bloqueada",
                    }, {"documental"})
                    self.assertEqual(paquete["documental"]["estado_global"], codigo)
                    self.assertEqual(paquete["resumen"]["clinica"]["codigo"], codigo)
                    self.assertEqual(paquete["resumen"]["clinica"]["motivo"], motivo)

    def test_ca22_sin_contenido_entrega_insuficiencia_sin_busqueda(self):
        with tempfile.TemporaryDirectory() as temporal:
            vacio = Path(temporal) / "vacio.pdf"
            vacio.touch()
            paquete = ejecutar([vacio], CONFIG, True).paquete_local()
            self.assertEqual(paquete["documental"]["estado_global"], "sin_contenido_utilizable")
            self.comprobar_entregas(paquete, dict.fromkeys(("documental", "clinica", "preparacion"), "ejecutada"),
                                     {"documental", "clinica", "preparacion", "campos"})
            for resultado in paquete["clinica"]["resultados"]:
                self.assertEqual(resultado["estado"], "ambiguo_o_insuficiente")
                self.assertIn("contenido utilizable", resultado["motivo"])
                self.assertEqual(resultado["menciones"], [])
                self.assertEqual(resultado["cobertura"]["documentos_evaluados"], [])
                self.assertIsNone(resultado["cobertura"]["desenlace_busqueda"])
            for campo in paquete["campos"]:
                self.assertIsNone(campo["valor"])
                self.assertIn("contenido utilizable", campo["motivo"])
            for campo in paquete["preparacion"]["campos"]:
                self.assertIsNone(campo["valor_preparado"])
                self.assertTrue(campo["origenes"])

    def test_configuracion_incompleta_conserva_documental_y_bloquea_dependientes(self):
        with tempfile.TemporaryDirectory() as temporal:
            ausente = Path(temporal) / "config-privada.json"
            with patch(PREFIJO + "extraer") as clinica, patch(PREFIJO + "preparar") as preparacion:
                paquete = ejecutar([PDF], ausente, True).paquete_local()
                clinica.assert_not_called()
                preparacion.assert_not_called()
                self.comprobar_entregas(paquete, {
                    "documental": "ejecutada", "clinica": "bloqueada", "preparacion": "bloqueada",
                }, {"documental"})
                self.assertEqual(paquete["resumen"]["clinica"]["codigo"], "configuracion_invalida")
                self.assertNotIn("config-privada", str(paquete))

    def test_fallo_o_entrega_invalida_en_clinica_conserva_doc_y_bloquea_rcp(self):
        def omitir_variables(entrada, configuracion):
            salida = extraer(entrada, configuracion)
            return salida.model_copy(update={"resultados": salida.resultados[:1]})

        for doble in ({"side_effect": RuntimeError("/ruta/privada.pdf")}, {"return_value": None},
                      {"side_effect": omitir_variables}):
            with (
                self.subTest(doble=doble),
                patch(PREFIJO + "extraer", **doble),
                patch(PREFIJO + "preparar") as preparacion,
            ):
                progreso = []
                paquete = ejecutar([PDF], CONFIG, True, progreso.append).paquete_local()
                preparacion.assert_not_called()
                self.assertEqual(progreso, ["documental", "clinica"])
                self.comprobar_entregas(paquete, {
                    "documental": "ejecutada", "clinica": "fallida", "preparacion": "bloqueada",
                }, {"documental"})
                self.assertIn("tipo_tumor1", paquete["resumen"]["clinica"]["referencias"]["variables"])
                self.assertIn("tipo_tumor1", paquete["resumen"]["preparacion"]["referencias"]["campos"])
                self.assertNotIn("privada", str(paquete))

    def test_fallo_documental_bloquea_ambas_etapas(self):
        with (
            patch(PREFIJO + "leer_pdf_digital", side_effect=RuntimeError("/ruta/privada.pdf")),
            patch(PREFIJO + "extraer") as clinica,
            patch(PREFIJO + "preparar") as preparacion,
        ):
            paquete = ejecutar([PDF], CONFIG, True).paquete_local()
            clinica.assert_not_called()
            preparacion.assert_not_called()
            self.comprobar_entregas(paquete, {
                "documental": "fallida", "clinica": "bloqueada", "preparacion": "bloqueada",
            }, set())
            self.assertNotIn("privada", str(paquete))

    def test_fallo_rcp_conserva_clinica_y_cli_persiste_resultado_parcial(self):
        data = ROOT / "data"
        data.mkdir(exist_ok=True)
        with (
            tempfile.TemporaryDirectory(dir=data) as temporal,
            patch(PREFIJO + "preparar", side_effect=ValueError("/ruta/privada.pdf")),
        ):
            salida = Path(temporal) / "parcial.json"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                codigo = main(["run", "--pdf", str(PDF), "--config", str(CONFIG),
                               "--single-patient", "--out", str(salida)])
            self.assertEqual(codigo, 2)
            self.assertIn("preparacion fallida", stderr.getvalue())
            self.assertNotIn("privada", stderr.getvalue())
            paquete = json.loads(salida.read_text(encoding="utf-8"))
            self.comprobar_entregas(paquete, {
                "documental": "ejecutada", "clinica": "ejecutada", "preparacion": "fallida",
            }, {"documental", "clinica"})
            cita = paquete["clinica"]["resultados"][0]["menciones"][0]["evidencias"][0]
            self.assertEqual(cita["fragmento"], "Tipo de tumor: sólido.")
            self.assertEqual(cita["referencia"]["documento_id"], "D1")
            self.assertNotIn("privada", str(paquete))
