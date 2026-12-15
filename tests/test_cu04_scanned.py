"""Regresión integrada de DOC-001 → CLI-001 → RCP-001 con PDF rasterizados."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from src.cu04.cli import extraer as extraer_clinica
from src.cu04.config import load_config
from src.cu04.doc import leer_pdf_digital
from src.cu04.orquestacion import ejecutar
from src.cu04.rcp import preparar
from src.ocr_benchmark.engines import Engine
from src.ocr_benchmark.pdf import Block, EngineError, Extraction


FIXTURES = Path(__file__).parent / "fixtures"
CONFIG = FIXTURES / "onco_309_342_367.json"


class RecorridoEscaneadoTest(unittest.TestCase):
    def setUp(self):
        modelos = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # La detección comprueba estas rutas antes de llamar a la fábrica doblada.
        for nombre in ("PP-OCRv6_small_det", "PP-OCRv6_small_rec"):
            (modelos / "official_models" / nombre).mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {
            "CU04_OCR_PADDLE_PYTHON": sys.executable,
            "CU04_OCR_MODELS": str(modelos),
        }))

    @staticmethod
    def motor(lineas, fuente="pp-ocrv6"):
        def extraer(pagina, caja, exclusiones, tipo):
            return Extraction(tuple(Block(linea, (.08, .08 + i * .06, .85, .12 + i * .06),
                                          fuente, str(i) if fuente == "tesseract" else None)
                                    for i, linea in enumerate(lineas)), route="ocr")
        return Engine(extraer, {"device": "cpu"})

    def comprobar_caso(self, caso: str, fecha_esperada: str | None):
        path = FIXTURES / f"onco_escaneado_{caso}.pdf"
        with pymupdf.open(path) as pdf:
            self.assertEqual(len(pdf), 1)
            self.assertEqual(pdf[0].get_text().strip(), "")
            self.assertEqual(len(pdf[0].get_images(full=True)), 1)

        lineas = ["Tipo de tumor: sólido.", "Recibió quimioterapia.",
                  ("El último seguimiento de la primera línea fue el 12/05/2024."
                   if fecha_esperada else "Última consulta el 12/05/2024.")]

        motor = self.motor(lineas)
        with patch("src.ocr_benchmark.paddle_adapter.paddle_engine", return_value=motor):
            recorrido = ejecutar([path], CONFIG, single_patient=True)
        self.assertTrue(all(x.estado == "ejecutada" for x in recorrido.resumen.values()),
                        recorrido.resumen)
        datos = recorrido.paquete_local()
        [documento] = datos["documental"]["documentos"]
        [pagina] = documento["paginas"]
        self.assertEqual((pagina["naturaleza"], pagina["estado"]),
                         ("escaneado", "contenido_disponible"))
        self.assertEqual([b["contenido"] for b in pagina["elementos"]], lineas)
        self.assertEqual([b["id"] for b in pagina["elementos"]], ["B1", "B2", "B3"])
        for bloque in pagina["elementos"]:
            caja = [float(valor) for valor in bloque["localizador"].split(",")]
            self.assertEqual(len(caja), 4)
            self.assertTrue(0 <= caja[0] < caja[2] <= 1)
            self.assertTrue(0 <= caja[1] < caja[3] <= 1)

        campos = {c["campo_id"]: c for c in datos["campos"]}
        resultados = {r["variable_id"]: r for r in datos["clinica"]["resultados"]}
        self.assertEqual([resultados[c]["menciones"][0]["valor"] for c in
                          ("tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l")],
                         ["Sólido", "Quimioterapia", fecha_esperada])
        self.assertEqual((campos["tipo_tumor1"]["valor"],
                          campos["tipo_tumor1"]["estado_clinico"],
                          campos["tipo_tumor1"]["estado_preparacion"]),
                         (1, "respaldado", "validado"))
        self.assertEqual((campos["tipo_de_tratamiento1"]["valor"],
                          campos["tipo_de_tratamiento1"]["estado_clinico"],
                          campos["tipo_de_tratamiento1"]["estado_preparacion"]),
                         ([2], "respaldado", "validado"))
        self.assertEqual(campos["tipo_de_tratamiento1"]["opciones"],
                         {"1": "indeterminada", "2": "marcada", "3": "indeterminada", "4": "indeterminada"})
        seguimiento = campos["fecha_ultimo_seguimiento_l"]
        self.assertEqual((seguimiento["valor"], seguimiento["estado_clinico"],
                          seguimiento["estado_preparacion"]),
                         (("12/05/2024", "respaldado", "validado") if fecha_esperada
                          else (None, "ambiguo_o_insuficiente", "sin_dato")))
        for campo in campos.values():
            for cita in campo["evidencias"]:
                self.assertEqual((cita["documento_id"], cita["pagina"]), ("D1", 1))
                bloque = next(b for b in pagina["elementos"] if b["id"] == cita["bloque_id"])
                self.assertIn(cita["fragmento"], bloque["contenido"])

    def test_seguimiento_explicito(self):
        self.comprobar_caso("seguimiento", "12/05/2024")

    def test_consulta_generica(self):
        self.comprobar_caso("consulta", None)

    def test_timeout_paddle_activa_contingencia_y_conserva_incidencia(self):
        path = FIXTURES / "onco_escaneado_seguimiento.pdf"
        lineas = ["Tipo de tumor: sólido.", "Recibió quimioterapia.",
                  "El último seguimiento de la primera línea fue el 12/05/2024."]
        with patch("src.cu04.doc._OCRLocal._paddle",
                   side_effect=EngineError("Tiempo límite del proceso Paddle superado", fatal=True)), \
             patch("src.cu04.doc._OCRLocal._tesseract", return_value=self.motor(lineas, "tesseract")):
            entrada = leer_pdf_digital(path, single_patient=True)
        self.assertEqual(entrada.estado_global, "procesado_con_incidencias")
        [pagina] = entrada.documentos[0].paginas
        self.assertEqual((pagina.naturaleza, pagina.estado, len(pagina.elementos)),
                         ("escaneado", "recuperacion_limitada", 3))
        [incidencia] = entrada.incidencias
        self.assertEqual((incidencia.referencia.documento_id, incidencia.referencia.pagina,
                          incidencia.referencia.region), ("D1", 1, "pagina_completa"))
        self.assertIn("Tiempo límite", incidencia.motivo)
        self.assertIn("Tesseract", incidencia.efecto)

    def test_fallo_de_ambos_motores_no_inventa_contenido(self):
        with patch("src.cu04.doc._OCRLocal._paddle",
                   side_effect=EngineError("Error durante la inferencia local de Paddle")), \
             patch("src.cu04.doc._OCRLocal._tesseract",
                   side_effect=EngineError("Tesseract terminó con un error")):
            entrada = leer_pdf_digital(FIXTURES / "onco_escaneado_consulta.pdf", single_patient=True)
        self.assertEqual(entrada.estado_global, "sin_contenido_utilizable")
        [pagina] = entrada.documentos[0].paginas
        self.assertEqual((pagina.naturaleza, pagina.estado, pagina.elementos),
                         ("escaneado", "sin_texto_recuperado", []))
        self.assertEqual(len(entrada.incidencias), 2)
        self.assertTrue(all(i.referencia.documento_id == "D1" and i.referencia.pagina == 1
                            and i.referencia.region == "pagina_completa"
                            for i in entrada.incidencias))

    def test_imagen_completamente_blanca_no_activa_ocr(self):
        with tempfile.TemporaryDirectory() as temporal:
            path = Path(temporal) / "blanca.pdf"
            pdf = pymupdf.open()
            pagina = pdf.new_page(width=420, height=320)
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
            pixmap.clear_with(255)
            pagina.insert_image(pagina.rect, pixmap=pixmap)
            pdf.save(path)
            pdf.close()
            with patch("src.cu04.doc._OCRLocal._paddle") as paddle:
                entrada = leer_pdf_digital(path, single_patient=True)
            paddle.assert_not_called()
        self.assertEqual(entrada.documentos[0].paginas[0].estado, "sin_texto_recuperado")
        self.assertEqual(entrada.incidencias, [])

    def test_cita_inventada_en_escaneo_se_rechaza(self):
        path = FIXTURES / "onco_escaneado_seguimiento.pdf"
        lineas = ["Tipo de tumor: sólido.", "Recibió quimioterapia.",
                  "El último seguimiento de la primera línea fue el 12/05/2024."]
        with patch("src.ocr_benchmark.paddle_adapter.paddle_engine",
                   return_value=self.motor(lineas)):
            documental = leer_pdf_digital(path, single_patient=True)
        configuracion = load_config(CONFIG)
        clinica = extraer_clinica(documental, configuracion).model_copy(deep=True)
        cita = clinica.resultados[0].menciones[0].evidencias[0]
        self.assertEqual((cita.referencia.documento_id, cita.referencia.pagina,
                          cita.referencia.elemento_id), ("D1", 1, "B1"))
        cita.fragmento = "Cita inexistente en el bloque"
        with self.assertRaisesRegex(ValueError, "cita clínica no coincide"):
            preparar(documental, clinica, configuracion)


if __name__ == "__main__":
    unittest.main()
