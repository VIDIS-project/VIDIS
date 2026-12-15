"""Regresiones de las fronteras públicas promovidas en la issue #29."""

import json
import unittest

from pydantic import ValidationError

from experiments.formato_intermedio_poc import contrato as contrato_anterior
from experiments.formato_intermedio_poc import modelo_pydantic as documental_anterior
from experiments.formato_intermedio_poc.cli_rcp import casos_sinteticos
from experiments.formato_intermedio_poc.cli_rcp import modelo_pydantic as clinico_anterior
from experiments.formato_intermedio_poc.salida_rcp import modelo as preparacion_anterior
from src.cu04.contracts import EntradaDocumental, ErrorIntegridad, SalidaClinica, SalidaPreparacion, SalidaPreparacionV2
from src.cu04.contracts import clinico, documental, preparacion
from tests.test_cu04_rcp import campo, ejecutar, mencion, resultado


class ContratosTest(unittest.TestCase):
    def test_m1_lector_rechaza_fecha_validada_imposible(self):
        salida = ejecutar([campo("fecha", "date_dmy")], resultado("fecha", mencion("29/02/2000")))
        datos = salida.model_dump(mode="json")
        datos["campos"][0]["valor_preparado"] = "31/02/2000"
        with self.assertRaisesRegex(ErrorIntegridad, "calendario"):
            preparacion.deserializar_json(json.dumps(datos), salida.clinica)

    def test_m2_revalida_version_y_tipo_en_instancias_y_cargas_anidadas(self):
        salida = ejecutar([campo("medida", "number")], resultado("medida", mencion(5)))
        version_invalida = salida.model_copy(update={"version_esquema": "3.0"})
        with self.assertRaises(ValidationError):
            preparacion.deserializar_datos(version_invalida, salida.clinica)
        campo_invalido = salida.campos[0].model_copy(update={"tipo_campo": "inexistente"})
        for datos in (salida.model_copy(update={"campos": [campo_invalido]}),
                      {"version_esquema": "2.0", "clinica": salida.clinica, "campos": [campo_invalido]}):
            with self.subTest(tipo=type(datos)), self.assertRaises(ValidationError):
                preparacion.deserializar_datos(datos, salida.clinica)

    def test_a4_estructura_rechaza_una_referencia_de_opcion_distinta_de_la_del_campo(self):
        definicion = campo("uso", "checkbox", options={"2": "Registro"}, matches={"Registro": 2})
        salida = ejecutar([definicion], resultado("uso", mencion("Registro")))
        datos = salida.model_dump(mode="json")
        datos["campos"][0]["opciones"][0]["correspondencia_ref"] = "regla-ajena"
        with self.assertRaisesRegex(ErrorIntegridad, "correspondencia"):
            preparacion.deserializar_json(json.dumps(datos), salida.clinica)

    def test_l2_lee_traza_historica_2_0_con_disyuncion_no_evaluable(self):
        expresion = "[base] = '1' or [base] = '2'"
        salida = ejecutar([campo("base", "number"), campo("fecha", "date_dmy")],
                          resultado("base", mencion(1)), resultado("fecha", mencion("29/02/2000")))
        datos = salida.model_dump(mode="json")
        datos["campos"][1]["dependencias"] = [{
            "tipo": "visibilidad", "regla_ref": "sintetico/visibilidad", "expresion": expresion,
            "estado": "no_evaluable", "motivo": "Expresión fuera de la gramática 2.0",
            "valores_usados": {"error": "La expresión contiene una condición o sintaxis no soportada",
                               "expresion": None},
            "aplicabilidad": "pendiente_de_determinar",
        }]
        registro = json.dumps(datos)
        leida = preparacion.deserializar_json(registro, salida.clinica)
        self.assertEqual(leida.campos[1].dependencias[0].estado, "no_evaluable")

    def test_preparacion_v2_lee_incorporacion_independiente_y_preserva_contrato_v1(self):
        entrada = documental.desde_datos(casos_sinteticos.entrada_documental())
        evidencia = casos_sinteticos.evidencia("D1", 2, "B1")
        resultado = casos_sinteticos.resultado(casos_sinteticos.mencion("M1", [evidencia]))
        salida_clinica = clinico.desde_datos(casos_sinteticos.salida(resultado), entrada)
        campo = {
            "campo_id": "material", "tipo_campo": "radio", "estado_preparacion": "validado",
            "valor_preparado": 0, "diccionario_ref": "diccionario-sintetico",
            "correspondencia_ref": "correspondencia-sintetica",
            "origenes": [{"resultado_id": "C1", "mencion_id": "M1"}],
            "incorporacion": {"estado": "proponible", "regla_ref": "regla-incorporacion",
                             "regla_adicional": "condicional"},
            "dependencias": [
                {"tipo": "visibilidad", "regla_ref": "regla-visibilidad", "expresion": "[ausente] = '1'",
                 "estado": "no_evaluable", "motivo": "Campo 'ausente' no disponible",
                 "aplicabilidad": "pendiente_de_determinar",
                 "valores_usados": {"campo": "ausente", "valor_actual": None}},
                {"tipo": "incorporacion", "regla_ref": "regla-incorporacion", "expresion": "[material] = '0'",
                 "estado": "cumplida", "motivo": "La condición de incorporación es verdadera",
                 "valores_usados": {"campo": "material", "valor_actual": "0", "valor_esperado": "0",
                                    "operador": "="}},
            ],
        }
        datos = {"version_esquema": "2.0", "clinica": salida_clinica.model_dump(mode="json"), "campos": [campo]}
        leida = preparacion_anterior.deserializar_json(json.dumps(datos), salida_clinica)
        self.assertIsInstance(leida, SalidaPreparacionV2)
        self.assertEqual(leida.version_esquema, "2.0")
        self.assertEqual(leida.campos[0].incorporacion.estado, "proponible")
        self.assertEqual(preparacion.deserializar_json(preparacion.a_json(leida), salida_clinica), leida)
        with self.assertRaises(ValidationError):
            preparacion.deserializar_datos({**datos, "version_esquema": "1"}, salida_clinica)

        campo["dependencias"][1]["valores_usados"]["valor_actual"] = "1"
        with self.assertRaisesRegex(ErrorIntegridad, "traza"):
            preparacion.deserializar_datos(datos, salida_clinica)

    def test_preparacion_v2_rechaza_valor_validado_de_mencion_contextual(self):
        entrada = documental.desde_datos(casos_sinteticos.entrada_documental())
        evidencia = casos_sinteticos.evidencia("D1", 2, "B1")
        mencion = casos_sinteticos.mencion("M1", [evidencia], rol="contextual")
        resultado = casos_sinteticos.resultado(mencion, estado="ambiguo_o_insuficiente", motivo="Contexto sintético")
        salida_clinica = clinico.desde_datos(casos_sinteticos.salida(resultado), entrada)
        campo = {
            "campo_id": "material", "tipo_campo": "radio", "estado_preparacion": "validado",
            "valor_preparado": 0, "diccionario_ref": "diccionario-sintetico",
            "correspondencia_ref": "correspondencia-sintetica",
            "origenes": [{"resultado_id": "C1", "mencion_id": "M1"}],
            "incorporacion": {"estado": "pendiente", "motivo": "Falta regla", "regla_adicional": "ausente"},
        }
        with self.assertRaisesRegex(ErrorIntegridad, "candidato clínico"):
            preparacion.deserializar_datos(
                {"version_esquema": "2.0", "clinica": salida_clinica, "campos": [campo]}, salida_clinica)

    def test_reexportaciones_comparten_las_definiciones_canonicas(self):
        for anterior, actual in (
            (documental_anterior.EntradaDocumental, EntradaDocumental),
            (clinico_anterior.SalidaClinica, SalidaClinica),
            (preparacion_anterior.SalidaPreparacion, SalidaPreparacion),
            (preparacion_anterior.SalidaPreparacionV2, SalidaPreparacionV2),
            (contrato_anterior.ErrorIntegridad, ErrorIntegridad),
        ):
            with self.subTest(contrato=actual.__name__):
                self.assertIs(anterior, actual)
                self.assertTrue(actual.__module__.startswith("src.cu04.contracts."))

    def test_carga_y_serializacion_conservan_cita_y_cobertura(self):
        entrada = documental.desde_json(json.dumps(casos_sinteticos.entrada_documental()))
        cita = "Diagnóstico confirmado de afección Alfa."
        evidencia = casos_sinteticos.evidencia("D1", 2, "B1", fragmento=cita)
        mencion = casos_sinteticos.mencion("M1", [evidencia])
        datos = casos_sinteticos.salida(casos_sinteticos.resultado(mencion))

        salida = clinico.desde_json(json.dumps(datos), entrada)
        preparada = preparacion.desde_datos(
            {"version_esquema": "1", "clinica": salida, "campos": []}, salida
        )
        self.assertEqual(preparacion.desde_json(preparacion.a_json(preparada), salida), preparada)
        resultado = json.loads(preparacion.a_json(preparada))["clinica"]["resultados"][0]
        self.assertEqual(resultado["cobertura"]["desenlace_busqueda"], "terminada")
        evidencia_serializada = resultado["menciones"][0]["evidencias"][0]
        self.assertEqual(evidencia_serializada["fragmento"], cita)
        self.assertEqual(
            evidencia_serializada["referencia"],
            {"documento_id": "D1", "pagina": 2, "elemento_id": "B1", "region": None},
        )

    def test_cita_inventada_en_bloque_existente_falla_al_cargar_json(self):
        entrada = documental.desde_datos(casos_sinteticos.entrada_documental())
        evidencia = casos_sinteticos.evidencia("D1", 2, "B1", fragmento="Afección Alfa descartada.")
        mencion = casos_sinteticos.mencion("M1", [evidencia])
        datos = casos_sinteticos.salida(casos_sinteticos.resultado(mencion))

        with self.assertRaisesRegex(ErrorIntegridad, "cita clínica no coincide") as error:
            clinico.desde_json(json.dumps(datos), entrada)
        self.assertIsInstance(error.exception, ValueError)
        self.assertEqual(error.exception.ruta, ("resultados", 0, "menciones", 0, "evidencias", 0, "fragmento"))
