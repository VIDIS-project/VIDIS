import json
import unittest
from copy import deepcopy

from pydantic import ValidationError

from .. import modelo_pydantic as doc
from ..cli_rcp import modelo_pydantic as cli
from ..cli_rcp.casos_sinteticos import salida
from ..contrato import ErrorIntegridad
from . import casos_sinteticos as casos
from . import modelo


class TestSalidaPreparacion(unittest.TestCase):
    def setUp(self):
        self.documental = doc.desde_datos(casos.entrada_documental())

    def clinica(self, *resultados):
        return cli.desde_datos(salida(*resultados), self.documental)

    def ida_y_vuelta(self, entrada_cli, *campos):
        datos = casos.carga(entrada_cli, *campos)
        original = modelo.desde_datos(deepcopy(datos), entrada_cli)
        serializado = modelo.a_json(original)
        self.assertEqual(json.loads(serializado), datos)
        reconstruido = modelo.desde_json(serializado, entrada_cli)
        self.assertEqual(reconstruido, original)
        return reconstruido

    def test_ca07_y_ca29_negacion_y_ausencia_de_dato(self):
        negacion = self.ida_y_vuelta(self.clinica(casos.alfa_negada()), casos.alfa_preparada(0))
        preparado, = negacion.campos
        candidato, = negacion.clinica.resultados[0].menciones
        self.assertIs(type(preparado.valor_preparado), int)
        self.assertEqual(preparado.valor_preparado, 0)
        self.assertEqual(preparado.estado_preparacion, "validado")
        self.assertEqual(preparado.incorporacion.estado, "proponible")
        self.assertIsNone(preparado.incorporacion.regla_ref)
        self.assertEqual(preparado.dependencias, [])
        self.assertEqual((candidato.valor, candidato.polaridad), ("afección Alfa", "negada"))
        self.assertEqual(candidato.evidencias[0].referencia.documento_id, "D1")

        definicion = casos.ALFA_ESTADO_SIN_REGLA_AUSENCIA
        self.assertIn(99, definicion["opciones"])
        clinica_ausente = self.clinica(casos.alfa_no_encontrada())
        ausencia = self.ida_y_vuelta(
            clinica_ausente, casos.alfa_sin_dato(),
            casos.campo(
                definicion["campo_id"], "sin_dato",
                casos.incorporacion("pendiente", "Falta autorización para codificar la ausencia"),
                diccionario_ref=definicion["diccionario_ref"], origenes=[casos.origen("C1")],
                motivo_sin_correspondencia="La opción existe, falta una regla aplicable al estado recibido",
            ),
        )
        self.assertEqual([(c.estado_preparacion, c.valor_preparado) for c in ausencia.campos],
                         [("sin_dato", None), ("sin_dato", None)])
        recibido, = ausencia.clinica.resultados
        self.assertEqual(recibido.estado, "no_encontrado")
        self.assertEqual(recibido.cobertura.documentos_evaluados, ["D6"])
        self.assertEqual(recibido.menciones, [])

        autorizada = self.ida_y_vuelta(clinica_ausente, casos.campo(
            "alfa_estado", "validado", casos.incorporacion("proponible"),
            correspondencia_ref="DS-01/autoriza-99-para-no-encontrado", origenes=[casos.origen("C1")],
            valor_preparado=99,
        ))
        self.assertEqual(autorizada.campos[0].valor_preparado, 99)

    def test_ca09_y_ca10_contradiccion_y_seleccion_temporal(self):
        preparado = self.ida_y_vuelta(
            self.clinica(casos.alfa_contradictoria(), casos.gamma_pendiente()),
            casos.campo(
                "alfa_estado", "pendiente", casos.incorporacion("pendiente", "Contradicción por revisar"),
                origenes=[casos.origen("C1")], correspondencia_ref="DS-01/estado-Alfa",
                incidencias=[{"tipo": "revision", "motivo": "Afirmación y negación en el mismo ámbito"}],
            ),
            casos.campo(
                "gamma_valor", "pendiente", casos.incorporacion("pendiente", "Selección temporal pendiente"),
                origenes=[casos.origen("C2")], correspondencia_ref="DS-01/valor-Gamma",
            ),
        )
        self.assertEqual([(c.estado_preparacion, c.valor_preparado) for c in preparado.campos],
                         [("pendiente", None), ("pendiente", None)])
        alfa, gamma = preparado.clinica.resultados
        self.assertEqual(alfa.estado, "contradictorio")
        self.assertEqual([(m.polaridad, m.evidencias[0].referencia.documento_id) for m in alfa.menciones],
                         [("afirmada", "D3"), ("negada", "D1")])
        self.assertTrue(gamma.seleccion_temporal_pendiente)
        self.assertEqual([(m.valor, m.fecha_hecho.expresion) for m in gamma.menciones], [(5, "2024"), (8, "2025")])

    def test_ca11_ca12_y_ca21_validacion_local_visibilidad_e_incorporacion(self):
        variantes = (
            (
                "CA11", casos.alfa_encontrada(), casos.alfa_preparada(1),
                [casos.dependencia("visibilidad", "DS-01/visibilidad", "cumplida"),
                 casos.dependencia("incorporacion", "DS-01/incorporacion", "cumplida")],
                casos.incorporacion("proponible", regla_ref="DS-01/incorporacion"),
            ),
            (
                "CA12 con negación", casos.alfa_negada(), casos.alfa_preparada(0),
                [casos.dependencia("visibilidad", "DS-01/visibilidad", "incumplida"),
                 casos.dependencia("incorporacion", "DS-01/incorporacion", "incumplida")],
                casos.incorporacion("excluida", "Regla explícita de exclusión", "DS-01/incorporacion"),
            ),
            (
                "CA12 sin dato", casos.alfa_no_encontrada(), casos.alfa_sin_dato(),
                [casos.dependencia("visibilidad", "DS-01/visibilidad", "no_evaluable", "Alfa sin dato"),
                 casos.dependencia("incorporacion", "DS-01/incorporacion", "no_evaluable", "Alfa sin dato")],
                casos.incorporacion("pendiente", "Dependencia no evaluable", "DS-01/incorporacion"),
            ),
            (
                "CA21", casos.alfa_negada(), casos.alfa_preparada(0),
                [casos.dependencia("visibilidad", "DS-01/visibilidad", "incumplida")],
                casos.incorporacion("pendiente", "Solo se suministró la regla de visibilidad"),
            ),
            (
                "Visibilidad incumplida con incorporación autorizada", casos.alfa_negada(), casos.alfa_preparada(0),
                [casos.dependencia("visibilidad", "DS-01/visibilidad", "incumplida"),
                 casos.dependencia("incorporacion", "DS-01/variante-incorpora-con-negacion", "cumplida")],
                casos.incorporacion("proponible"),
            ),
            (
                "Visibilidad incumplida con regla en la decisión", casos.alfa_negada(), casos.alfa_preparada(0),
                [casos.dependencia("visibilidad", "DS-01/visibilidad", "incumplida")],
                casos.incorporacion("proponible", regla_ref="DS-01/variante-incorporacion-directa"),
            ),
        )
        for caso, alfa, campo_alfa, dependencias, decision in variantes:
            with self.subTest(caso=caso):
                detalle = casos.detalle_preparado(decision, *dependencias)
                preparado = self.ida_y_vuelta(self.clinica(alfa, casos.detalle_alfa()), campo_alfa, detalle)
                resultado_alfa, resultado_detalle = preparado.campos
                self.assertEqual(resultado_alfa.valor_preparado, campo_alfa["valor_preparado"])
                self.assertEqual((resultado_detalle.estado_preparacion, resultado_detalle.valor_preparado),
                                 ("validado", casos.DETALLE))
                self.assertEqual(resultado_detalle.incorporacion.estado, decision["estado"])

    def test_exige_exclusion_con_dependencia_de_incorporacion_incumplida(self):
        clinica = self.clinica(casos.alfa_negada(), casos.detalle_alfa())
        decisiones = (
            casos.incorporacion("proponible", regla_ref="DS-01/incorporacion"),
            casos.incorporacion("pendiente", "Revisión pendiente", "DS-01/incorporacion"),
        )
        for decision in decisiones:
            with self.subTest(estado=decision["estado"]):
                detalle = casos.detalle_preparado(
                    decision,
                    casos.dependencia("visibilidad", "DS-01/visibilidad", "incumplida"),
                    casos.dependencia("incorporacion", "DS-01/incorporacion", "incumplida"),
                )
                datos = casos.carga(clinica, casos.alfa_preparada(0), detalle)
                with self.assertRaisesRegex(ErrorIntegridad, "dependencia de incorporación incumplida") as error:
                    modelo.desde_datos(datos, clinica)
                self.assertEqual(error.exception.ruta, ("campos", 1, "incorporacion", "estado"))

    def test_ca21_rechaza_proponer_con_visibilidad_incumplida_y_sin_regla(self):
        clinica = self.clinica(casos.alfa_negada(), casos.detalle_alfa())
        detalle = casos.detalle_preparado(
            casos.incorporacion("proponible"),
            casos.dependencia("visibilidad", "DS-01/visibilidad", "incumplida"),
        )
        datos = casos.carga(clinica, casos.alfa_preparada(0), detalle)
        with self.assertRaisesRegex(ErrorIntegridad, "sin regla de incorporación") as error:
            modelo.desde_datos(datos, clinica)
        self.assertEqual(error.exception.ruta, ("campos", 1, "incorporacion", "estado"))

    def test_ca13_y_ca16_campos_especiales_y_resultados_independientes(self):
        preparado = self.ida_y_vuelta(
            self.clinica(casos.fecha_del_hecho(), casos.gamma_fuera_de_rango()),
            casos.fecha_preparada(),
            casos.campo(
                "gamma_valor", "incompatible", casos.incorporacion("pendiente", "Valor fuera de rango"),
                correspondencia_ref="DS-01/valor-Gamma", origenes=[casos.origen("C2", "M1")],
                validaciones_refs=["DS-01/rango-0-100"],
                incidencias=[{"tipo": "validacion", "motivo": "Candidato mayor que el límite de DS-01"}],
            ),
            casos.campo(
                "derivado_gamma", "no_es_campo_de_entrada",
                casos.incorporacion("excluida", "Campo calculado", "DS-01/campo-calculado"),
                motivo_sin_correspondencia="Campo calculado sin asignación ordinaria",
            ),
            casos.campo(
                "instrucciones", "no_es_campo_de_entrada",
                casos.incorporacion("excluida", "Campo descriptivo", "DS-01/campo-descriptivo"),
                motivo_sin_correspondencia="Campo descriptivo sin asignación ordinaria",
            ),
        )
        self.assertEqual([(c.campo_id, c.estado_preparacion, c.valor_preparado) for c in preparado.campos], [
            ("fecha_hecho", "validado", "2020-07-06"), ("gamma_valor", "incompatible", None),
            ("derivado_gamma", "no_es_campo_de_entrada", None), ("instrucciones", "no_es_campo_de_entrada", None),
        ])
        origen, = preparado.campos[0].origenes
        cli_origen = next(c for c in preparado.clinica.resultados if c.id == origen.resultado_id)
        mencion = next(m for m in cli_origen.menciones if m.id == origen.mencion_id)
        self.assertEqual([(ev.referencia.documento_id, ev.referencia.pagina, ev.referencia.elemento_id, ev.aporta)
                          for ev in mencion.evidencias],
                         [("D1", 2, "B1", ["mencion"]), ("D2", 4, "B2", ["fecha_hecho"])])
        self.assertEqual(preparado.clinica.resultados[1].menciones[0].valor, 125)

    def test_ca20_lectura_parcial_y_trazabilidad_insuficiente(self):
        gamma_validado = casos.campo(
            "gamma_valor", "validado", casos.incorporacion("proponible"),
            correspondencia_ref="DS-01/valor-Gamma", origenes=[casos.origen("C2", "M1")], valor_preparado=5,
        )
        gamma = casos.gamma_legible_con_incidencia()
        parcial = self.ida_y_vuelta(self.clinica(casos.fecha_del_hecho(), gamma), gamma_validado)
        self.assertEqual(parcial.campos[0].valor_preparado, 5)
        cobertura = parcial.clinica.resultados[1].cobertura
        incidencia, = cobertura.incidencias
        self.assertEqual((incidencia.referencia.documento_id, incidencia.referencia.pagina), ("D4", 2))

        campo_pendiente = casos.campo(
            "gamma_valor", "pendiente", casos.incorporacion("pendiente", "Trazabilidad insuficiente"),
            correspondencia_ref="DS-01/valor-Gamma", origenes=[casos.origen("C2", "M1")],
            incidencias=[{"tipo": "trazabilidad", "motivo": "El candidato carece de evidencia localizable"}],
        )
        evidencia_incompleta = deepcopy(gamma["menciones"][0]["evidencias"][0])
        del evidencia_incompleta["referencia"]["pagina"]
        for evidencias in ([], [evidencia_incompleta]):
            with self.subTest(hay_fragmento=bool(evidencias)):
                gamma["menciones"][0]["evidencias"] = evidencias
                # Se prueba la respuesta defensiva de RCP ante una entrada que CLI rechazaría.
                incompleta = cli.SalidaClinica.model_validate(salida(casos.fecha_del_hecho(), gamma))
                pendiente = self.ida_y_vuelta(incompleta, casos.fecha_preparada(), campo_pendiente)
                self.assertEqual(pendiente.campos[0].valor_preparado, "2020-07-06")
                self.assertEqual((pendiente.campos[1].estado_preparacion, pendiente.campos[1].valor_preparado),
                                 ("pendiente", None))
                self.assertEqual(pendiente.clinica.resultados[1].menciones[0].valor, 5)
                with self.assertRaisesRegex(ErrorIntegridad, "falta evidencia localizable"):
                    modelo.desde_datos(casos.carga(incompleta, gamma_validado), incompleta)

    def test_rechaza_valor_incompatible_con_estado(self):
        clinica = self.clinica(casos.alfa_negada())
        for estado, valor in (("validado", None), ("sin_dato", 0)):
            with self.subTest(estado=estado):
                datos = casos.alfa_preparada(0)
                datos.update(estado_preparacion=estado, valor_preparado=valor)
                with self.assertRaises(ErrorIntegridad) as error:
                    modelo.desde_datos(casos.carga(clinica, datos), clinica)
                self.assertEqual(error.exception.ruta, ("campos", 0, "valor_preparado"))

    def test_rechaza_referencia_clinica_inexistente(self):
        clinica = self.clinica(casos.fecha_del_hecho())
        for clave, origen in (("resultado_id", casos.origen("C99", "M1")),
                              ("mencion_id", casos.origen("C1", "M99"))):
            with self.subTest(clave=clave):
                datos = casos.fecha_preparada()
                datos["origenes"] = [origen]
                with self.assertRaises(ErrorIntegridad) as error:
                    modelo.desde_datos(casos.carga(clinica, datos), clinica)
                self.assertEqual(error.exception.ruta, ("campos", 0, "origenes", 0, clave))

    def test_detecta_evidencia_perdida_en_json(self):
        clinica = self.clinica(casos.fecha_del_hecho())
        preparado = modelo.desde_datos(casos.carga(clinica, casos.fecha_preparada()), clinica)
        datos = json.loads(modelo.a_json(preparado))
        datos["clinica"]["resultados"][0]["menciones"][0]["evidencias"].pop()
        with self.assertRaises(ErrorIntegridad) as error:
            modelo.desde_json(json.dumps(datos), clinica)
        self.assertEqual(error.exception.ruta, ("clinica",))

    def test_rechaza_dependencia_incumplida_con_origen_sin_dato(self):
        clinica = self.clinica(casos.alfa_no_encontrada(), casos.detalle_alfa())
        for tipo, regla_ref in (("visibilidad", "DS-01/visibilidad"), ("incorporacion", "DS-01/incorporacion")):
            with self.subTest(tipo=tipo):
                detalle = casos.detalle_preparado(
                    casos.incorporacion("pendiente", "Alfa sin dato"),
                    casos.dependencia(tipo, regla_ref, "incumplida"),
                )
                with self.assertRaises(ErrorIntegridad) as error:
                    modelo.desde_datos(casos.carga(clinica, casos.alfa_sin_dato(), detalle), clinica)
                self.assertEqual(error.exception.ruta, ("campos", 1, "dependencias", 0, "estado"))

    def test_rechaza_fallo_de_validacion_inferido_de_incorporacion_pendiente(self):
        clinica = self.clinica(casos.alfa_negada(), casos.detalle_alfa())
        detalle = casos.detalle_preparado(casos.incorporacion("pendiente", "Regla de incorporación sin decidir"))
        detalle.update(estado_preparacion="incompatible", valor_preparado=None)
        with self.assertRaises(ErrorIntegridad) as error:
            modelo.desde_datos(casos.carga(clinica, detalle), clinica)
        self.assertEqual(error.exception.ruta, ("campos", 0, "incidencias"))

    def test_evolucion_y_propiedades_desconocidas(self):
        clinica = self.clinica(casos.fecha_del_hecho())
        datos = casos.carga(clinica, casos.fecha_preparada())
        del datos["campos"][0]["validaciones_refs"]
        leido = modelo.desde_json(json.dumps(datos), clinica)
        self.assertEqual(leido.campos[0].validaciones_refs, [])

        marca = "VALOR SINTÉTICO EN PROPIEDAD NO DECLARADA"
        variantes = (
            ({**datos, "metadato_nuevo": marca}, ("metadato_nuevo",), "extra_forbidden"),
            ({**datos, "version_esquema": "2"}, ("version_esquema",), "literal_error"),
            ({**datos, "campos": [{**datos["campos"][0], "opcional_nuevo": marca}]},
             ("campos", 0, "opcional_nuevo"), "extra_forbidden"),
            ({**datos, "campos": [{**datos["campos"][0], "estado_preparacion": "nuevo_estado"}]},
             ("campos", 0, "estado_preparacion"), "literal_error"),
        )
        for carga, ruta, codigo in variantes:
            with self.subTest(ruta=ruta):
                with self.assertRaises(ValidationError) as error:
                    modelo.desde_json(json.dumps(carga), clinica)
                detalle, = error.exception.errors(include_input=False)
                self.assertEqual((detalle["loc"], detalle["type"]), (ruta, codigo))
                self.assertNotIn(marca, str(error.exception))
