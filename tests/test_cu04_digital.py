"""Recorrido observable de la issue 17 mediante el comando local."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
CONFIG = FIXTURES / "onco_309_342_367.json"
DATA = ROOT / "data"


class RecorridoDigitalTest(unittest.TestCase):
    def ejecutar(self, nombre):
        DATA.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DATA) as temporal:
            salida = Path(temporal) / "nuevo" / "resultado.json"
            comando = [
                sys.executable, "-m", "src.cu04", "run",
                "--pdf", str(FIXTURES / nombre),
                "--config", str(CONFIG),
                "--single-patient", "--out", str(salida),
            ]
            proceso = subprocess.run(comando, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proceso.returncode, 0, proceso.stderr)
            self.assertTrue(salida.is_file())
            datos = json.loads(salida.read_text(encoding="utf-8"))
        self.assertEqual(datos["version"], 1)
        self.assertEqual(datos["version_contrato_clinico"], "1.1")
        self.assertEqual(datos["preparacion"]["version_esquema"], "1")
        self.assertEqual(
            {campo["campo_id"] for campo in datos["campos"]},
            {"tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"},
        )
        return datos, {campo["campo_id"]: campo for campo in datos["campos"]}

    def comprobar_citas(self, datos):
        documentos = {documento["id"]: documento for documento in datos["documental"]["documentos"]}
        clinicos = {resultado["variable_id"]: resultado for resultado in datos["clinica"]["resultados"]}
        preparados = {campo["campo_id"]: campo for campo in datos["preparacion"]["campos"]}
        for campo in datos["campos"]:
            identificador = campo["campo_id"]
            self.assertEqual(campo["estado_clinico"], clinicos[identificador]["estado"])
            self.assertEqual(campo["estado_preparacion"], preparados[identificador]["estado_preparacion"])
            self.assertEqual(campo["valor"], preparados[identificador]["valor_preparado"])
            for cita in campo["evidencias"]:
                documento = documentos[cita["documento_id"]]
                pagina = next(p for p in documento["paginas"] if p["numero"] == cita["pagina"])
                bloque = next(b for b in pagina["elementos"] if b["id"] == cita["bloque_id"])
                self.assertIn(cita["fragmento"], bloque["contenido"])

    def test_seguimiento_explicito(self):
        datos, campos = self.ejecutar("onco_digital_seguimiento.pdf")
        self.comprobar_citas(datos)
        self.assertEqual(
            [(r["menciones"][0]["valor"], r["cobertura"]["desenlace_busqueda"])
             for r in datos["clinica"]["resultados"]],
            [("Sólido", "terminada"), ("Quimioterapia", "terminada"), ("12/05/2024", "terminada")],
        )
        self.assertEqual((campos["tipo_tumor1"]["valor"], campos["tipo_tumor1"]["estado_clinico"], campos["tipo_tumor1"]["estado_preparacion"]), (1, "respaldado", "validado"))
        self.assertEqual((campos["tipo_de_tratamiento1"]["valor"], campos["tipo_de_tratamiento1"]["opciones"]), ([2], {"1": "indeterminada", "2": "marcada", "3": "indeterminada", "4": "indeterminada"}))
        self.assertEqual((campos["tipo_de_tratamiento1"]["estado_clinico"], campos["tipo_de_tratamiento1"]["estado_preparacion"]), ("respaldado", "validado"))
        self.assertEqual((campos["fecha_ultimo_seguimiento_l"]["valor"], campos["fecha_ultimo_seguimiento_l"]["estado_clinico"], campos["fecha_ultimo_seguimiento_l"]["estado_preparacion"]), ("12/05/2024", "respaldado", "validado"))
        self.assertEqual(campos["fecha_ultimo_seguimiento_l"]["visibilidad"], "sin condición visible en el escaneo")
        self.assertEqual([campos[c]["evidencias"][0]["fragmento"] for c in ("tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l")],
                         ["Tipo de tumor: sólido.", "Recibió quimioterapia.", "El último seguimiento de la primera línea fue el 12/05/2024."])
        for campo in campos.values():
            self.assertEqual(campo["evidencias"][0]["pagina"], 1)
            self.assertTrue(campo["evidencias"][0]["bloque_id"])

    def test_consulta_generica_no_propone_seguimiento(self):
        datos, campos = self.ejecutar("onco_digital_consulta.pdf")
        self.comprobar_citas(datos)
        self.assertEqual(campos["tipo_tumor1"]["valor"], 1)
        self.assertEqual(campos["tipo_de_tratamiento1"]["valor"], [2])
        self.assertEqual(campos["tipo_de_tratamiento1"]["opciones"],
                         {"1": "indeterminada", "2": "marcada", "3": "indeterminada", "4": "indeterminada"})
        self.assertEqual((campos["tipo_tumor1"]["estado_preparacion"], campos["tipo_de_tratamiento1"]["estado_preparacion"]), ("validado", "validado"))
        self.assertEqual((campos["tipo_tumor1"]["evidencias"][0]["fragmento"], campos["tipo_de_tratamiento1"]["evidencias"][0]["fragmento"]),
                         ("Tipo de tumor: sólido.", "Recibió quimioterapia."))
        seguimiento = campos["fecha_ultimo_seguimiento_l"]
        self.assertIsNone(seguimiento["valor"])
        self.assertEqual((seguimiento["estado_clinico"], seguimiento["estado_preparacion"]), ("ambiguo_o_insuficiente", "sin_dato"))
        self.assertIn("vínculo", seguimiento["motivo"])
        self.assertEqual(seguimiento["evidencias"][0]["fragmento"], "Última consulta el 12/05/2024.")
        self.assertEqual(seguimiento["visibilidad"], "sin condición visible en el escaneo")

    def test_cli_rechaza_salida_fuera_de_data(self):
        with tempfile.TemporaryDirectory() as temporal:
            salida = Path(temporal) / "resultado.json"
            proceso = subprocess.run([
                sys.executable, "-m", "src.cu04", "run",
                "--pdf", str(FIXTURES / "onco_digital_seguimiento.pdf"), "--config", str(CONFIG),
                "--single-patient", "--out", str(salida),
            ], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proceso.returncode, 2)
            self.assertEqual(proceso.stdout, "")
            self.assertIn("La salida debe quedar bajo data/", proceso.stderr)
            self.assertFalse(salida.exists())

    def test_preparacion_rechaza_cita_inventada_en_bloque_existente(self):
        from src.cu04.cli import extraer
        from src.cu04.config import load_config
        from src.cu04.doc import leer_pdf_digital
        from src.cu04.rcp import preparar

        documental = leer_pdf_digital(FIXTURES / "onco_digital_seguimiento.pdf", single_patient=True)
        self.assertTrue(type(documental).__module__.startswith("src.cu04.contracts."))
        configuracion = load_config(CONFIG)
        clinica = extraer(documental, configuracion).model_copy(deep=True)
        evidencia = clinica.resultados[0].menciones[0].evidencias[0]
        self.assertEqual(evidencia.referencia.documento_id, "D1")
        self.assertEqual(evidencia.referencia.pagina, 1)
        self.assertEqual(evidencia.referencia.elemento_id, "B1")
        evidencia.fragmento = "El paciente tiene diabetes"

        with self.assertRaisesRegex(ValueError, "cita clínica no coincide"):
            preparar(documental, clinica, configuracion)


if __name__ == "__main__":
    unittest.main()
