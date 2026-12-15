"""Criterios CLI-001-CA22 a CA24 en el recorrido con motor inyectado."""

import tempfile
import unittest
from pathlib import Path

from src.cu04.orquestacion import ejecutar

FIXTURES = Path(__file__).parent / "fixtures"
PDF = FIXTURES / "onco_digital_seguimiento.pdf"
CONFIG = FIXTURES / "onco_309_342_367.json"


class MotorDoble:
    def __init__(self, propuestas):
        self.propuestas = propuestas

    def extraer(self, entrada):
        return self.propuestas(entrada)


class MotorIntegradoTest(unittest.TestCase):
    def test_ca23_busqueda_incompleta_no_demuestra_ausencia(self):
        for desenlace in ("interrumpida", "truncada", "fallida"):
            with self.subTest(desenlace=desenlace):
                def propuestas(entrada):
                    return tuple({
                        "variable_id": variable.id,
                        "desenlace_busqueda": desenlace,
                        "bloques_evaluados": [],
                    } for variable in entrada.variables)

                recorrido = ejecutar([PDF], CONFIG, True, motor=MotorDoble(propuestas))
                self.assertEqual(recorrido.resumen["clinica"].estado, "ejecutada")
                self.assertEqual(len(recorrido.clinica.resultados), 3)
                for resultado in recorrido.clinica.resultados:
                    self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
                    self.assertEqual(resultado.menciones, [])
                    self.assertEqual(resultado.cobertura.desenlace_busqueda, desenlace)
                    self.assertEqual(resultado.cobertura.documentos_evaluados, [])
                    self.assertIn(desenlace, resultado.motivo)
                    self.assertIn("D1/p1/B1", resultado.motivo)

    def test_ca22_ambas_variantes_omiten_motor(self):
        def propuestas(_):
            self.fail("Se inició la búsqueda sin contenido evaluable")

        motor = MotorDoble(propuestas)
        rechazado = ejecutar([PDF], CONFIG, False, motor=motor)
        self.assertEqual(rechazado.resumen["clinica"].estado, "bloqueada")
        self.assertIsNone(rechazado.clinica)
        with tempfile.TemporaryDirectory() as temporal:
            vacio = Path(temporal) / "vacio.pdf"
            vacio.touch()
            admitido = ejecutar([vacio], CONFIG, True, motor=motor)
        self.assertIsNotNone(admitido.preparacion)
        for resultado in admitido.clinica.resultados:
            self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
            self.assertIsNone(resultado.cobertura.desenlace_busqueda)

    def test_ca23_conserva_candidato_independiente_y_cobertura_del_corte(self):
        for bloque_parcial in (False, True):
            with self.subTest(bloque_parcial=bloque_parcial):
                self.comprobar_candidato_tras_corte(bloque_parcial)

    def comprobar_candidato_tras_corte(self, bloque_parcial):
        def propuestas(entrada):
            referencia = {"documento_id": "D1", "pagina": 1, "elemento_id": "B1"}
            return ({
                "variable_id": entrada.variables[0].id,
                "desenlace_busqueda": "truncada",
                "bloques_evaluados": [] if bloque_parcial else [referencia],
                "bloques_parciales": [referencia] if bloque_parcial else [],
                "menciones": [{
                    "id": "M1", "rol": "candidato", "polaridad": "afirmada",
                    "sujeto": "paciente", "valor": "Sólido",
                    "evidencias": [{
                        "referencia": referencia,
                        "fragmento": "Tipo de tumor: sólido.", "aporta": ["mencion"],
                    }],
                }],
            }, *({
                "variable_id": variable.id,
                "desenlace_busqueda": "truncada",
                "bloques_evaluados": [],
            } for variable in entrada.variables[1:]))

        recorrido = ejecutar([PDF, PDF], CONFIG, True, motor=MotorDoble(propuestas))
        self.assertEqual(recorrido.resumen["clinica"].estado, "ejecutada")
        tumor = recorrido.clinica.resultados[0]
        self.assertEqual(tumor.estado, "respaldado")
        self.assertEqual(tumor.cobertura.documentos_evaluados, ["D1"])
        self.assertEqual(tumor.menciones[0].valor, "Sólido")
        self.assertIn("D2/p1/B1", tumor.motivo)
        self.assertIn("truncada", tumor.motivo)
        if bloque_parcial:
            self.assertIn("Bloques evaluados parcialmente (D1/p1/B1)", tumor.motivo)

    def test_propuesta_invalida_conserva_las_otras_variables_hasta_revision(self):
        from src.cu04.reglas_piloto import MotorReglasPiloto
        from src.cu04.web.presentation import present_result

        def propuestas(entrada):
            resultado = MotorReglasPiloto().extraer(entrada)
            resultado[1].menciones[0].evidencias[0].fragmento = "Tipo de tumor: sólido."
            return resultado

        recorrido = ejecutar([PDF], CONFIG, True, motor=MotorDoble(propuestas))
        self.assertEqual(recorrido.resumen["clinica"].estado, "ejecutada")
        self.assertEqual(recorrido.resumen["preparacion"].estado, "ejecutada")
        self.assertEqual([x.valor_preparado for x in recorrido.preparacion.campos], [1, None, "12/05/2024"])
        revision = present_result("synthetic", recorrido, uploaded=False)
        self.assertEqual([x.value for x in revision.fields], [1, None, "12/05/2024"])
        self.assertTrue(revision.fields[0].evidence)
        self.assertTrue(revision.fields[2].evidence)
        self.assertEqual(revision.fields[1].clinicalState, "ambiguo_o_insuficiente")
        self.assertEqual([x.code for x in revision.issues], ["cita_no_literal"])

    def test_relacion_invalida_conserva_mencion_verificada_sin_preparar_valor(self):
        from src.cu04.contracts.clinico import Relacion
        from src.cu04.reglas_piloto import MotorReglasPiloto

        for extremo in ("M1", "inexistente"):
            def propuestas(entrada):
                resultado = MotorReglasPiloto().extraer(entrada)
                resultado[1].relaciones = [
                    Relacion(primera_id="M1", segunda_id=extremo, tipo="contradiccion")
                ]
                return resultado

            with self.subTest(extremo=extremo):
                recorrido = ejecutar([PDF], CONFIG, True, motor=MotorDoble(propuestas))
                tratamiento = recorrido.clinica.resultados[1]
                self.assertEqual(tratamiento.estado, "ambiguo_o_insuficiente")
                self.assertEqual(tratamiento.cobertura.desenlace_busqueda, "interrumpida")
                self.assertEqual(len(tratamiento.menciones[0].evidencias), 1)
                self.assertEqual(tratamiento.relaciones, [])
                self.assertIsNone(recorrido.preparacion.campos[1].valor_preparado)

    def test_no_conserva_evidencia_fuera_de_cobertura_ni_fecha_sin_respaldo(self):
        from src.cu04.reglas_piloto import MotorReglasPiloto

        for codigo in ("cobertura_referencia_no_enviada", "evidencia_referencia_no_examinada", "evidencia_fecha_ausente"):
            def propuestas(entrada):
                lote = MotorReglasPiloto().extraer(entrada)
                fecha = lote[2]
                if codigo == "cobertura_referencia_no_enviada":
                    fecha.bloques_evaluados.append(fecha.bloques_evaluados[0].model_copy(update={"pagina": 99}))
                elif codigo == "evidencia_referencia_no_examinada":
                    fecha.bloques_evaluados = fecha.bloques_evaluados[:2]
                else:
                    fecha.menciones[0].evidencias[0].aporta = ["mencion"]
                return lote

            with self.subTest(codigo=codigo):
                recorrido = ejecutar([PDF], CONFIG, True, motor=MotorDoble(propuestas))
                fecha = recorrido.clinica.resultados[2]
                self.assertEqual(fecha.estado, "ambiguo_o_insuficiente")
                self.assertEqual(len(fecha.menciones), int(codigo == "cobertura_referencia_no_enviada"))
                self.assertIsNone(recorrido.preparacion.campos[2].valor_preparado)
                self.assertEqual([d.codigo for d in recorrido.diagnosticos], [codigo])

    def test_lote_duplicado_o_ajeno_sigue_bloqueando_preparacion(self):
        from src.cu04.reglas_piloto import MotorReglasPiloto

        for ajeno in (False, True):
            def propuestas(entrada):
                primero, segundo, tercero = MotorReglasPiloto().extraer(entrada)
                return (primero, segundo, tercero.model_copy(update={"variable_id": "ajena"}) if ajeno else primero)

            with self.subTest(ajeno=ajeno):
                recorrido = ejecutar([PDF], CONFIG, True, motor=MotorDoble(propuestas))
                self.assertIsNone(recorrido.clinica)
                self.assertIsNone(recorrido.preparacion)
                self.assertEqual(recorrido.resumen["preparacion"].estado, "bloqueada")
                self.assertEqual([d.codigo for d in recorrido.diagnosticos], ["integridad_lote_incompatible"])

    def test_ca24_solo_excluye_region_con_etiqueta_literal_y_regla_explicita(self):
        from src.cu04.cli import extraer_con_motor
        from src.cu04.contracts.documental import desde_datos
        from src.cu04.motor_extraccion import Definicion

        etiqueta = "Resultado de la prueba Épsilon"
        for texto, esperado in ((etiqueta, "no_encontrado"), ("Prueba sin identificar", "ambiguo_o_insuficiente")):
            with self.subTest(texto=texto):
                documental = desde_datos({
                    "id": "E1", "estado_global": "procesado_con_incidencias",
                    "documentos": [{
                        "id": "D1", "nombre_archivo": "sintetico.pdf", "estado_validacion": "admitido",
                        "paginas": [
                            {"numero": 1, "naturaleza": "digital", "estado": "contenido_disponible",
                             "elementos": [{"id": "B1", "clase": "texto", "contenido": "Gamma"}]},
                            {"numero": 2, "naturaleza": "mixto", "estado": "recuperacion_limitada",
                             "elementos": [{"id": "B1", "clase": "texto", "contenido": texto}]},
                        ],
                    }],
                    "incidencias": [{
                        "motivo": "Región ilegible", "efecto": "Lectura limitada",
                        "referencia": {"documento_id": "D1", "pagina": 2, "elemento_id": "B1", "region": "R1"},
                    }],
                })
                variable = Definicion("alfa", "sintetico/alfa", {}, etiquetas_ajenas=(etiqueta,))
                [resultado] = extraer_con_motor(documental, (variable,), MotorDoble(lambda _: ({
                    "variable_id": "alfa", "desenlace_busqueda": "terminada",
                    "bloques_evaluados": [
                        {"documento_id": "D1", "pagina": 1, "elemento_id": "B1"},
                        {"documento_id": "D1", "pagina": 2, "elemento_id": "B1"},
                    ],
                },))).resultados
                self.assertEqual(resultado.estado, esperado)
                self.assertEqual(resultado.cobertura.incidencias, documental.incidencias)
                if esperado == "no_encontrado":
                    self.assertIn("D1/p2/B1/R1", resultado.motivo)
                    self.assertIn(etiqueta, resultado.motivo)

    def test_ausencia_requiere_bloques_completos_aunque_el_motor_declare_fin(self):
        for completa, estado in ((False, "ambiguo_o_insuficiente"), (True, "no_encontrado")):
            with self.subTest(completa=completa):
                def propuestas(entrada):
                    bloques = [
                        {"documento_id": d.id, "pagina": p.numero, "elemento_id": b.id}
                        for d in entrada.entrada.documentos for p in d.paginas for b in p.elementos
                    ]
                    return tuple({
                        "variable_id": variable.id,
                        "desenlace_busqueda": "terminada",
                        "bloques_evaluados": bloques if completa else bloques[:1],
                    } for variable in entrada.variables)

                recorrido = ejecutar([PDF], CONFIG, True, motor=MotorDoble(propuestas))
                self.assertEqual([r.estado for r in recorrido.clinica.resultados], [estado] * 3)
                for resultado in recorrido.clinica.resultados:
                    self.assertEqual(resultado.cobertura.documentos_evaluados, ["D1"])
                    if not completa:
                        self.assertIn("D1/p1/B2", resultado.motivo)

    def test_candidato_familiar_anterior_no_prepara_valor_ni_activa_dependencia(self):
        import json

        import pymupdf

        from src.cu04.config import load_config
        from src.cu04.reglas_piloto import MotorReglasPiloto

        cita_familiar = "La madre del paciente tiene linfoma."

        def propuestas(entrada):
            resultados = MotorReglasPiloto().extraer(entrada)
            paciente = resultados[0].menciones[0]
            evidencia = paciente.evidencias[0].model_copy(update={
                "fragmento": cita_familiar,
                "referencia": paciente.evidencias[0].referencia.model_copy(update={"documento_id": "D2"}),
            })
            familiar = paciente.model_copy(update={
                "id": "F1", "sujeto": "familiar", "valor": "Linfoma", "evidencias": [evidencia],
            })
            resultados[0].menciones.insert(0, familiar)
            return resultados

        config = load_config(CONFIG)
        config["fields"][0]["matches"]["linfoma"] = 3
        with tempfile.TemporaryDirectory() as temporal:
            pdf_familiar = Path(temporal) / "familiar.pdf"
            config_path = Path(temporal) / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((50, 50), cita_familiar)
                pdf.save(pdf_familiar)
            recorrido = ejecutar([PDF, pdf_familiar], config_path, True, motor=MotorDoble(propuestas))

        familiar, paciente = recorrido.clinica.resultados[0].menciones
        self.assertEqual(familiar.sujeto, "familiar")
        self.assertEqual(familiar.evidencias[0].fragmento, cita_familiar)
        tumor = recorrido.preparacion.campos[0]
        self.assertEqual(tumor.valor_preparado, 1)
        self.assertEqual([o.mencion_id for o in tumor.origenes], [paciente.id])
        from src.cu04.config import diccionario_rcp
        from src.cu04.rcp import preparar

        config_v2 = diccionario_rcp(config).model_dump(mode="json")
        config_v2["fields"][2]["visibility"] = "[tipo_tumor1] = '3'"
        config_v2["fields"][2]["incorporation"] = {
            "rule_ref": "sintetico/incorporacion",
            "expression": "[tipo_tumor1] = '3'",
        }

        salida, _ = preparar(
            recorrido.documental, recorrido.clinica, config_v2
        )

        self.assertEqual(salida.campos[0].valor_preparado, 1)
        self.assertEqual(
            [o.mencion_id for o in salida.campos[0].origenes],
            [paciente.id],
        )
        seguimiento = salida.campos[2]
        self.assertEqual({d.tipo: d.estado for d in seguimiento.dependencias},
                         {"visibilidad": "incumplida", "incorporacion": "incumplida"})
