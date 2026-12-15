import json
import tempfile
import unittest
from pathlib import Path

from src.cu04.config import ConfigError, diccionario_rcp, load_config
from src.cu04.rcp import preparar
from tests.test_cu04_rcp import campo, entregas, mencion, resultado


FIXTURE = Path(__file__).parent / "fixtures" / "onco_309_342_367.json"


class ConfiguracionRCPTest(unittest.TestCase):
    def test_m3_v1_requiere_migrar_las_reglas_personalizadas_antes_de_evaluarlas(self):
        reglas = (
            {"visibility": "[tipo_tumor1] = 'Sólido'", "incorporation_rule": "[tipo_tumor1] = 'Sólido'"},
            {"visibility": "[ausente] = '2'", "incorporation_rule": "[tipo_tumor1] = '1'"},
            {"incorporation_rule": "[tipo_tumor1] = '1'"},
        )
        for personalizada in reglas:
            with self.subTest(regla=personalizada):
                config = json.loads(FIXTURE.read_text(encoding="utf-8"))
                config["fields"][2].update(personalizada)
                with tempfile.TemporaryDirectory() as temp:
                    ruta = Path(temp) / "config.json"
                    ruta.write_text(json.dumps(config), encoding="utf-8")
                    with self.assertRaisesRegex(ConfigError, "versión 2"):
                        load_config(ruta)
                with self.assertRaisesRegex(ConfigError, "versión 2"):
                    diccionario_rcp(config)

    def test_m4_configuracion_incompleta_devuelve_un_diagnostico_controlado(self):
        for config in ({}, {"version": 1, "fields": [None]},
                       {"version": 1, "fields": [{"id": "c", "kind": "checkbox",
                                                  "matches": {"X": 7}, "options": {}}]},
                       {"version": 2, "fields": []},
                       {"version": 2.0, "dictionary_ref": "sintetico", "fields": []}):
            with self.subTest(config=config):
                with self.assertRaises(ConfigError):
                    diccionario_rcp(config)

    def test_m4_cargador_v1_rechaza_elemento_adicional_y_codigo_desconocido(self):
        for cambio in ("campo_nulo", "codigo"):
            with self.subTest(cambio=cambio), tempfile.TemporaryDirectory() as temp:
                config = json.loads(FIXTURE.read_text(encoding="utf-8"))
                if cambio == "campo_nulo":
                    config["fields"].append(None)
                else:
                    config["fields"][1]["matches"] = {"X": 7}
                ruta = Path(temp) / "config.json"
                ruta.write_text(json.dumps(config), encoding="utf-8")
                with self.assertRaises(ConfigError):
                    load_config(ruta)

    def test_m4_una_definicion_incompleta_deja_pendiente_solo_el_campo_afectado(self):
        entrada, clinica = entregas(resultado("otro", mencion(5)))
        config = {"version": 2, "dictionary_ref": "sintetico", "fields": [
            {"id": "sin_tipo"}, campo("sin_opciones", "checkbox"), campo("otro", "number"),
        ]}
        salida, _ = preparar(entrada, clinica, config)
        sin_tipo, sin_opciones, otro = salida.campos
        self.assertEqual((sin_tipo.estado_preparacion, sin_tipo.tipo_campo), ("pendiente", None))
        self.assertEqual((sin_opciones.estado_preparacion, sin_opciones.incidencias[0].tipo),
                         ("pendiente", "definicion"))
        self.assertEqual(otro.valor_preparado, 5)
