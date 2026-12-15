"""Regresiones sintéticas de DOC-001-CA04 y CA07–CA11 a través del CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from src.cu04.doc import digital, leer_pdf_digital


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
CONFIG = FIXTURES / "onco_309_342_367.json"
DATA = ROOT / "data"
MARCADOR = "Tipo de tumor: sólido."


def crear_pdf(path, textos, **opciones):
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as pdf:
        for texto in textos:
            pagina = pdf.new_page()
            if texto:
                pagina.insert_text((50, 50), texto)
        pdf.save(path, **opciones)
    return path


class MultiPDFTest(unittest.TestCase):
    def setUp(self):
        DATA.mkdir(exist_ok=True)
        self.temporal = Path(self.enterContext(tempfile.TemporaryDirectory(dir=DATA)))
        self.valido = FIXTURES / "onco_digital_seguimiento.pdf"

    def ejecutar_cli(self, pdfs, *, single_patient=True, estado=0):
        salida = self.temporal / "resultado.json"
        salida.unlink(missing_ok=True)
        comando = [
            sys.executable, "-m", "src.cu04", "run",
            "--config", str(CONFIG), "--out", str(salida),
        ]
        for pdf in pdfs:
            comando.extend(["--pdf", str(pdf)])
        if single_patient:
            comando.append("--single-patient")
        proceso = subprocess.run(comando, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proceso.returncode, estado, proceso.stderr)
        self.assertEqual(proceso.stdout, "")
        self.assertTrue(salida.is_file(), proceso.stderr)
        return json.loads(salida.read_text(encoding="utf-8")), proceso.stderr

    def test_ca04_mismo_nombre_y_cita_conservan_dos_origenes(self):
        pdf1 = crear_pdf(self.temporal / "uno/informe.pdf", [MARCADOR, "MARCADOR UNO"])
        pdf2 = crear_pdf(self.temporal / "dos/informe.pdf", ["MARCADOR DOS", MARCADOR])
        datos, _ = self.ejecutar_cli([pdf1, pdf2])
        documentos = datos["documental"]["documentos"]
        self.assertEqual([(d["id"], d["nombre_archivo"]) for d in documentos],
                         [("D1", "informe.pdf"), ("D2", "informe.pdf")])
        self.assertEqual(
            [(d["id"], p["numero"], b["id"], b["contenido"])
             for d in documentos for p in d["paginas"] for b in p["elementos"]],
            [("D1", 1, "B1", MARCADOR), ("D1", 2, "B1", "MARCADOR UNO"),
             ("D2", 1, "B1", "MARCADOR DOS"), ("D2", 2, "B1", MARCADOR)],
        )
        tumor = next(campo for campo in datos["campos"] if campo["campo_id"] == "tipo_tumor1")
        self.assertEqual(tumor["valor"], 1)
        self.assertEqual(
            [(c["documento_id"], c["pagina"], c["bloque_id"], c["fragmento"])
             for c in tumor["evidencias"]],
            [("D1", 1, "B1", MARCADOR), ("D2", 2, "B1", MARCADOR)],
        )

    def test_ca07_ca08_ca10_rechazos_distintos_aislados_y_con_pdf_valido(self):
        vacio = self.temporal / "vacio.pdf"
        vacio.touch()
        dañado = self.temporal / "dañado.pdf"
        dañado.write_bytes(b"%PDF-1.4\n%%EOF\n")
        incompatible = self.temporal / "incompatible.pdf"
        incompatible.write_bytes(b"Texto sintetico renombrado como PDF")
        protegido = crear_pdf(
            self.temporal / "protegido.pdf", ["MARCADOR PROTEGIDO"],
            encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="sintetico-admin", user_pw="sintetico-lectura",
        )
        with pymupdf.open(protegido) as pdf:
            self.assertTrue(pdf.needs_pass)
        for pdf, motivo in (
            (vacio, "PDF vacío"), (dañado, "PDF dañado o no abrible"),
            (incompatible, "Formato incompatible con PDF"), (protegido, "PDF protegido con contraseña"),
        ):
            for acompañado in (False, True):
                with self.subTest(pdf=pdf.name, acompañado=acompañado):
                    pdfs = [pdf, self.valido] if acompañado else [pdf]
                    datos, err = self.ejecutar_cli(pdfs)
                    documental = datos["documental"]
                    self.assertEqual(documental["estado_global"],
                                     "procesado_con_incidencias" if acompañado else "sin_contenido_utilizable")
                    self.assertEqual(len(documental["documentos"]), len(pdfs))
                    rechazado = documental["documentos"][0]
                    self.assertEqual((rechazado["id"], rechazado["nombre_archivo"], rechazado["estado_validacion"],
                                      rechazado["paginas"]), ("D1", pdf.name, "rechazado", []))
                    [incidencia] = documental["incidencias"]
                    self.assertEqual(incidencia["motivo"], motivo)
                    self.assertEqual(incidencia["referencia"]["documento_id"], "D1")
                    self.assertIsNone(incidencia["referencia"]["pagina"])
                    if acompañado:
                        admitido = documental["documentos"][1]
                        self.assertEqual((admitido["id"], admitido["estado_validacion"]), ("D2", "admitido"))
                        self.assertEqual(admitido["paginas"][0]["elementos"][0]["contenido"], MARCADOR)
                        [cita] = datos["campos"][0]["evidencias"]
                        self.assertEqual((cita["documento_id"], cita["pagina"], cita["fragmento"]),
                                         ("D2", 1, MARCADOR))
                    else:
                        self.assertEqual(err, "")
                        for resultado in datos["clinica"]["resultados"]:
                            self.assertEqual(resultado["estado"], "ambiguo_o_insuficiente")
                            self.assertIsNone(resultado["cobertura"]["desenlace_busqueda"])
                        for campo in datos["campos"]:
                            self.assertIsNone(campo["valor"])
                            self.assertIn("contenido utilizable", campo["motivo"])

    def test_ca09_cli_conserva_motivo_de_entrada_no_admitida(self):
        for pdfs, declaracion, motivo in (
            ([], True, "No se proporcionaron archivos PDF"),
            ([self.valido], False, "Falta declaración de paciente único"),
        ):
            with self.subTest(declaracion=declaracion):
                datos, stderr = self.ejecutar_cli(pdfs, single_patient=declaracion, estado=2)
                documental = datos["documental"]
                self.assertEqual(documental["estado_global"], "entrada_no_admitida")
                self.assertEqual(documental["documentos"], [])
                self.assertEqual(documental["incidencias"][0]["motivo"], motivo)
                self.assertIn("bloqueada", stderr)
                self.assertIn("entrada_no_admitida", stderr)
                self.assertIn(motivo, stderr)
                self.assertNotIn("clinica", datos)
                self.assertNotIn("preparacion", datos)

    def test_ca11_pagina_vacia_registrada_sin_incidencia(self):
        pdf = crear_pdf(self.temporal / "dos_paginas.pdf", [MARCADOR, None])
        datos, _ = self.ejecutar_cli([pdf])
        documental = datos["documental"]
        self.assertEqual(documental["estado_global"], "procesado_sin_incidencias_detectadas")
        self.assertEqual(documental["incidencias"], [])
        [documento] = documental["documentos"]
        self.assertEqual(documento["numero_paginas"], 2)
        legible, vacia = documento["paginas"]
        self.assertEqual((legible["numero"], legible["elementos"][0]["contenido"]), (1, MARCADOR))
        self.assertEqual((vacia["numero"], vacia["estado"], vacia["elementos"]),
                         (2, "sin_texto_recuperado", []))
        self.assertEqual(datos["campos"][0]["evidencias"][0]["pagina"], 1)

    def test_ca11_pdf_admitido_con_una_unica_pagina_vacia(self):
        pdf = crear_pdf(self.temporal / "una_pagina_vacia.pdf", [None])
        entrada = leer_pdf_digital(pdf, single_patient=True)
        self.assertEqual(entrada.estado_global, "sin_contenido_utilizable")
        self.assertEqual(entrada.incidencias, [])
        [documento] = entrada.documentos
        self.assertEqual((documento.estado_validacion, documento.numero_paginas), ("admitido", 1))
        [pagina] = documento.paginas
        self.assertEqual((pagina.numero, pagina.estado, pagina.elementos), (1, "sin_texto_recuperado", []))

    def test_error_de_lectura_de_una_pagina_conserva_las_otras(self):
        pdf = crear_pdf(self.temporal / "tres_paginas.pdf", ["ANTES", "FALLO", "DESPUÉS"])

        def extraer_pagina(pagina, caja, exclusiones):
            if pagina.number == 1:
                raise RuntimeError("/ruta/privada.pdf")
            return digital(pagina, caja, exclusiones)

        with patch("src.cu04.doc.digital", side_effect=extraer_pagina):
            entrada = leer_pdf_digital(pdf, single_patient=True)
        self.assertEqual(entrada.estado_global, "procesado_con_incidencias")
        [documento] = entrada.documentos
        self.assertEqual(documento.estado_validacion, "admitido")
        self.assertEqual([(p.numero, p.estado, [b.contenido for b in p.elementos]) for p in documento.paginas],
                         [(1, "contenido_disponible", ["ANTES"]), (2, "error_de_procesamiento", []),
                          (3, "contenido_disponible", ["DESPUÉS"])])
        [incidencia] = entrada.incidencias
        self.assertEqual((incidencia.referencia.documento_id, incidencia.referencia.pagina), ("D1", 2))
        self.assertNotIn("privada", incidencia.motivo)
