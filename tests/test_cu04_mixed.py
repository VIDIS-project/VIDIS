"""DOC-001-CA03/CA12: texto digital e imagen en una página."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from src.cu04.doc import leer_pdf_digital
from src.ocr_benchmark.engines import Engine
from src.ocr_benchmark.pdf import Block, EngineError, Extraction


class PaginaMixtaTest(unittest.TestCase):
    def setUp(self):
        self.dir = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.dir) / "mixto.pdf"

    def crear_pdf(self, duplicar_etiqueta=False):
        with pymupdf.open() as image_pdf:
            image_page = image_pdf.new_page(width=320, height=60)
            image_page.insert_text((8, 39), "VALOR MECANOGRAFIADO 314", fontsize=18)
            image = image_page.get_pixmap(dpi=240, alpha=False).tobytes("png")
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=500, height=240)
            page.insert_text((30, 104), "NOTA:", fontsize=18)
            page.insert_image(pymupdf.Rect(100, 65, 430, 127), stream=image)
            if duplicar_etiqueta:
                with pymupdf.open() as label_pdf:
                    label = label_pdf.new_page(width=70, height=30)
                    label.insert_text((0, 20), "NOTA:", fontsize=18)
                    raster = label.get_pixmap(dpi=240, alpha=False).tobytes("png")
                page.insert_image(pymupdf.Rect(30, 84, 100, 114), stream=raster, overlay=False)
            pdf.save(self.path)

    def motor(self, duplicar_etiqueta=False):
        def extraer(pagina, caja, exclusiones, tipo):
            bloques = [Block("VALOR MECANOGRAFIADO 314", (.22, .34, .83, .48), "pp-ocrv6")]
            if duplicar_etiqueta:
                bloques.append(Block("NOTA:", (.06, .35, .19, .45), "pp-ocrv6"))
            return Extraction(tuple(bloques), route="ocr")
        return Engine(extraer, {"device": "cpu"})

    def test_conserva_etiqueta_y_valor_con_ubicacion(self):
        self.crear_pdf()
        with patch("src.cu04.doc._OCRLocal._paddle", return_value=self.motor()):
            result = leer_pdf_digital(self.path, single_patient=True)
        [page] = result.documentos[0].paginas
        self.assertEqual(page.naturaleza, "mixto")
        self.assertEqual([x.contenido for x in page.elementos],
                         ["NOTA:", "VALOR MECANOGRAFIADO 314"])
        for item in page.elementos:
            coords = [float(x) for x in item.localizador.split(",")]
            self.assertTrue(0 <= coords[0] < coords[2] <= 1)
            self.assertTrue(0 <= coords[1] < coords[3] <= 1)

    def test_etiqueta_superpuesta_no_se_duplica(self):
        self.crear_pdf(duplicar_etiqueta=True)
        with patch("src.cu04.doc._OCRLocal._paddle", return_value=self.motor(True)):
            result = leer_pdf_digital(self.path, single_patient=True)
        textos = [x.contenido for x in result.documentos[0].paginas[0].elementos]
        self.assertEqual(textos.count("NOTA:"), 1)
        self.assertIn("VALOR MECANOGRAFIADO 314", textos)

    def test_fallo_de_ocr_conserva_etiqueta_y_localiza_incidencia(self):
        self.crear_pdf()
        with patch("src.cu04.doc._OCRLocal._paddle", side_effect=EngineError("Paddle no disponible")), \
             patch("src.cu04.doc._OCRLocal._tesseract", side_effect=EngineError("Tesseract no disponible")):
            result = leer_pdf_digital(self.path, single_patient=True)
        [page] = result.documentos[0].paginas
        self.assertEqual((page.naturaleza, page.estado), ("mixto", "recuperacion_limitada"))
        self.assertEqual([x.contenido for x in page.elementos], ["NOTA:"])
        self.assertEqual(result.estado_global, "procesado_con_incidencias")
        self.assertEqual(result.incidencias[0].referencia.region, "imagen_1")

    def test_ocr_sin_bloques_deja_limitacion_localizada(self):
        self.crear_pdf()
        with patch("src.cu04.doc._OCRLocal._paddle",
                   return_value=Engine(lambda *_: Extraction(), {"device": "cpu"})):
            result = leer_pdf_digital(self.path, single_patient=True)
        [page] = result.documentos[0].paginas
        self.assertEqual([x.contenido for x in page.elementos], ["NOTA:"])
        self.assertEqual((page.naturaleza, page.estado), ("mixto", "recuperacion_limitada"))
        self.assertEqual(result.incidencias[0].referencia.region, "imagen_1")


if __name__ == "__main__":
    unittest.main()
