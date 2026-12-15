"""Issue #34 sobre el recorrido integrado y el arnés de #30, sin red."""

import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from src.cu04.adaptador_llm import AdaptadorLLM, ConfiguracionLLM, RespuestaInferencia
from src.cu04.orquestacion import ejecutar

FIXTURES = Path(__file__).parent / "fixtures"
PDF = FIXTURES / "onco_digital_seguimiento.pdf"
CONFIG = FIXTURES / "onco_309_342_367.json"
REF = "1"


class ClienteDoble:
    def __init__(self, responder):
        self.responder = responder
        self.llamadas = []

    def inferir(self, solicitud, config):
        self.llamadas.append((solicitud, config))
        return self.responder(json.loads(solicitud.datos_json))


def respuesta(datos):
    return RespuestaInferencia(json.dumps({
        "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
        "bloques_evaluados": [b["referencia"] for b in datos["bloques"]],
        "menciones": [{
            "id": "M1", "rol": "candidato", "sujeto": "paciente", "polaridad": "afirmada",
            "valor": "Sólido", "temporalidad": "actual",
            "evidencias": [{"referencia": REF, "fragmento": "Tipo de tumor: sólido.", "aporta": ["mencion"]}],
        }] if datos["variable"]["id"] == "tipo_tumor1" else [],
    }))


class AdaptadorLLMTest(unittest.TestCase):
    def test_pipeline_envia_solo_bloques_y_definicion_con_esquema(self):
        cliente = ClienteDoble(respuesta)
        config = ConfiguracionLLM("modelo-ficticio", credencial="secreto-ficticio")
        recorrido = ejecutar([PDF], CONFIG, True, motor=AdaptadorLLM(config, cliente))
        self.assertEqual(recorrido.resumen["clinica"].estado, "ejecutada")
        self.assertEqual(len(cliente.llamadas), 3)
        solicitud, recibida = cliente.llamadas[0]
        self.assertIs(recibida, config)
        self.assertIn("bloques_evaluados", solicitud.esquema_json["properties"])
        self.assertIn("literal", solicitud.instrucciones)
        datos = json.loads(solicitud.datos_json)
        self.assertEqual(set(datos), {"variable", "bloques"})
        self.assertEqual(datos["bloques"][0], {"referencia": REF, "texto": "Tipo de tumor: sólido."})
        self.assertNotIn(PDF.name, solicitud.datos_json)
        self.assertNotIn("secreto-ficticio", repr(config) + solicitud.datos_json)
        tumor = recorrido.clinica.resultados[0]
        self.assertEqual((tumor.estado, tumor.menciones[0].temporalidad), ("respaldado", "actual"))
        self.assertEqual(recorrido.preparacion.campos[0].valor_preparado, 1)

    def test_ambito_efectivo_y_valor_numerico_nullable_del_catalogo(self):
        from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado
        from tests.test_evaluacion_clinica import CASOS_PRUEBA, EvaluadorClinico

        casos = tuple(c for c in CASOS_PRUEBA if c.id.startswith(("CA11_", "CA12_")))
        def abstener(datos):
            return RespuestaInferencia(json.dumps({
                "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
                "bloques_evaluados": [b["referencia"] for b in datos["bloques"]],
                "menciones": [],
            }))

        cliente = ClienteDoble(abstener)
        motor = AdaptadorMotorIntegrado("sintetico", AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente))
        informe = EvaluadorClinico(motor).evaluar(casos)
        self.assertEqual(informe.casos_ejecutados, 2)
        variables = [json.loads(s.datos_json)["variable"] for s, _ in cliente.llamadas]
        self.assertEqual([v["ambito_temporal"] for v in variables], [None, "1 de mayo de 2024"])
        for variable, (solicitud, _) in zip(variables, cliente.llamadas, strict=True):
            self.assertEqual(variable["criterios"]["unit"], "unidades")
            valor = solicitud.esquema_json["$defs"]["Mencion"]["properties"]["valor"]
            self.assertEqual(valor["anyOf"], [{"type": "number"}, {"type": "null"}])

    def test_corpus_desarrollo_acreditado_separa_observaciones_y_abstencion(self):
        from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado
        from tests.test_evaluacion_clinica import CASOS_DESARROLLO, EvaluadorClinico

        def responder(datos):
            variable, bloques = datos["variable"], datos["bloques"]
            menciones = []
            if variable["id"] == "omicron":
                for i, (fecha, valor, bloque) in enumerate(zip(
                    ("2027-06-11", "2028-06-12"), (2.75, 3.25), bloques, strict=True,
                ), start=1):
                    rol = "contextual" if variable["ambito_temporal"] and i == 1 else "candidato"
                    menciones.append({
                        "id": f"M{i}", "rol": rol, "polaridad": "afirmada", "sujeto": "paciente",
                        "valor": valor, "unidad": "mmol/L", "fecha_hecho": {"expresion": fecha, "precision": "dia"},
                        "evidencias": [{
                            "referencia": bloque["referencia"], "fragmento": bloque["texto"],
                            "aporta": ["mencion", "fecha_hecho"],
                        }],
                    })
            return RespuestaInferencia(json.dumps({
                "variable_id": variable["id"], "desenlace_busqueda": "terminada",
                "bloques_evaluados": [b["referencia"] for b in bloques], "menciones": menciones,
            }))

        doble = ClienteDoble(responder)
        motor = AdaptadorMotorIntegrado("sintetico", AdaptadorLLM(ConfiguracionLLM("ficticio"), doble))
        informe = EvaluadorClinico(motor).evaluar(CASOS_DESARROLLO)
        self.assertEqual(len(doble.llamadas), 3)
        self.assertEqual(len(informe.resultados_benchmark), 4)
        self.assertTrue(all(all(r["aciertos"].values()) for r in informe.resultados_benchmark))

    def test_pdf_copiado_y_modo_externo_quedan_bloqueados(self):
        with tempfile.TemporaryDirectory() as directorio:
            copia = Path(directorio) / PDF.name
            shutil.copyfile(PDF, copia)
            for origen, modo in ((copia, "sintetico"), (PDF, "externo")):
                with self.subTest(modo=modo):
                    cliente = ClienteDoble(respuesta)
                    recorrido = ejecutar([origen], CONFIG, True,
                                         motor=AdaptadorLLM(ConfiguracionLLM("ficticio", modo=modo), cliente))
                    self.assertIsNone(recorrido.clinica)
                    self.assertEqual(recorrido.resumen["clinica"].estado, "bloqueada")
                    self.assertEqual(cliente.llamadas, [])

    def test_inferencia_incompleta_y_errores_no_demuestran_ausencia(self):
        def fallo(_):
            raise RuntimeError("secreto de la respuesta remota")

        def incompleta(datos):
            return RespuestaInferencia(json.dumps({
                "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
                "bloques_evaluados": [],
            }))

        for responder, esperado in (
            (lambda _: RespuestaInferencia('{"secreto":', "truncada"), "truncada"),
            (lambda _: RespuestaInferencia('{"secreto":'), "fallida"),
            (lambda _: RespuestaInferencia('{"secreto":"salida inválida"}'), "fallida"),
            (fallo, "fallida"),
            (incompleta, "interrumpida"),
        ):
            with self.subTest(desenlace=esperado):
                cliente = ClienteDoble(responder)
                recorrido = ejecutar([PDF], CONFIG, True,
                                     motor=AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente))
                self.assertEqual(len(cliente.llamadas), 3)
                for resultado in recorrido.clinica.resultados:
                    self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
                    self.assertEqual(resultado.cobertura.desenlace_busqueda, esperado)
                    self.assertTrue(resultado.motivo)
                    self.assertNotIn("secreto", resultado.motivo)

    def test_conserva_cita_literal_ante_corte_de_entrada_o_salida(self):
        for config, fin in (
            (ConfiguracionLLM("ficticio", max_caracteres_documento=len("Tipo de tumor: sólido.")), "terminada"),
            (ConfiguracionLLM("ficticio"), "truncada"),
        ):
            with self.subTest(fin=fin):
                cliente = ClienteDoble(lambda datos: RespuestaInferencia(respuesta(datos).contenido, fin))
                recorrido = ejecutar([PDF], CONFIG, True, motor=AdaptadorLLM(config, cliente))
                tumor = recorrido.clinica.resultados[0]
                self.assertEqual(tumor.estado, "respaldado")
                self.assertEqual(tumor.cobertura.desenlace_busqueda, "truncada")
                self.assertEqual(tumor.menciones[0].evidencias[0].fragmento, "Tipo de tumor: sólido.")
                if fin == "terminada":
                    datos = json.loads(cliente.llamadas[0][0].datos_json)
                    self.assertEqual([b["referencia"] for b in datos["bloques"]], [REF])

    def test_bloquea_derivado_alterado_definicion_libre_y_texto_etiquetado(self):
        from unittest.mock import patch

        from src.cu04.adaptador_llm import ErrorProcedenciaSintetica
        from src.cu04.cli import extraer
        from src.cu04.config import load_config
        from src.cu04.doc import leer_pdf_digital

        cliente = ClienteDoble(respuesta)
        motor = AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente)
        original = leer_pdf_digital(PDF, True)
        alterado = original.model_copy(deep=True)
        alterado.documentos[0].paginas[0].elementos[0].contenido = "Texto pegado etiquetado sintético"
        config = load_config(CONFIG)
        con_texto_libre = load_config(CONFIG)
        con_texto_libre["fields"][0]["prefix"] = "Dato que no pertenece a la fixture"
        for entrada, configuracion, origen in (
            (original, config, ()),
            (alterado, config, (PDF,)),
            (original, con_texto_libre, (PDF,)),
        ):
            with self.assertRaisesRegex(ErrorProcedenciaSintetica, "Procedencia sintética no acreditada"):
                extraer(entrada, configuracion, motor=motor, origen_pdf=origen)
        with tempfile.TemporaryDirectory() as directorio:
            fixture = Path(directorio) / PDF.name
            fixture.write_bytes(PDF.read_bytes() + b"\n% Fixture alterada")
            with patch("src.cu04.procedencia_llm._FIXTURES", fixture.parent):
                with self.assertRaises(ErrorProcedenciaSintetica):
                    extraer(original, config, motor=motor, origen_pdf=(fixture,))
        self.assertEqual(cliente.llamadas, [])

    def test_arnes_evalua_afirmacion_negacion_y_cita_fabricada(self):
        from unittest.mock import patch

        from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado
        from tests.test_evaluacion_clinica import CASOS_PRUEBA, EvaluadorClinico

        casos = tuple(
            replace(c, esperados=(replace(c.esperados[0], valor_esperado="Alfa"),))
            for c in CASOS_PRUEBA if c.id in ("CA01_afirmacion_simple", "CA02_negacion_explicita")
        )
        for fabricar in (False, True):
            with self.subTest(fabricar=fabricar):
                def responder(datos):
                    primero = datos["bloques"][0]
                    negada = "no presenta" in primero["texto"]
                    return RespuestaInferencia(json.dumps({
                        "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
                        "bloques_evaluados": [b["referencia"] for b in datos["bloques"]],
                        "menciones": [{
                            "id": "M1", "rol": "candidato", "sujeto": "paciente",
                            "polaridad": "negada" if negada else "afirmada", "valor": "Alfa",
                            "evidencias": [{
                                "referencia": primero["referencia"], "aporta": ["mencion"],
                                "fragmento": "Cita fabricada" if fabricar and not negada else primero["texto"],
                            }],
                        }],
                    }))

                cliente = ClienteDoble(responder)
                motor = AdaptadorMotorIntegrado("llm-sintetico", AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente))
                with patch("tests.test_evaluacion_clinica.CASOS_PRUEBA", casos):
                    informe = EvaluadorClinico(motor).evaluar()
                self.assertEqual(len(cliente.llamadas), 2)
                self.assertEqual(informe.casos_ejecutados, 2)
                exactitud = informe.metricas["exactitud_verificable"]
                self.assertEqual(exactitud.fallos_evidencia, int(fabricar))
                self.assertEqual((exactitud.fallos_estado, exactitud.fallos_valor), (0, 0))

    def test_bloquea_alias_en_data_aunque_apunte_a_pdf_autorizado(self):
        data = FIXTURES.parents[1] / "data"
        data.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=data) as directorio:
            alias = Path(directorio) / PDF.name
            alias.symlink_to(PDF.resolve())
            cliente = ClienteDoble(respuesta)
            recorrido = ejecutar([alias], CONFIG, True,
                                 motor=AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente))
            self.assertEqual(recorrido.resumen["clinica"].estado, "bloqueada")
            self.assertEqual(cliente.llamadas, [])

    def test_arnes_separa_busqueda_fallida_de_errores_clinicos(self):
        from unittest.mock import patch

        from experiments.extraccion_clinica_poc.motor_integrado import AdaptadorMotorIntegrado
        from tests.test_evaluacion_clinica import CASOS_PRUEBA, EvaluadorClinico

        caso = next(c for c in CASOS_PRUEBA if c.id == "CA01_afirmacion_simple")
        cliente = ClienteDoble(lambda _: RespuestaInferencia("Texto inválido con secreto"))
        motor = AdaptadorMotorIntegrado("llm-sintetico", AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente))
        with patch("tests.test_evaluacion_clinica.CASOS_PRUEBA", (caso,)):
            informe = EvaluadorClinico(motor).evaluar()
        self.assertEqual(len(informe.errores_ejecucion), 1)
        self.assertNotIn("secreto", informe.errores_ejecucion[0])
        exactitud = informe.metricas["exactitud_verificable"]
        self.assertEqual((exactitud.fallos_valor, exactitud.fallos_estado, exactitud.fallos_evidencia), (0, 0, 0))
