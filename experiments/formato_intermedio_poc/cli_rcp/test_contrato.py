import json
import unittest
from copy import deepcopy

from pydantic import ValidationError

from .. import modelo_dataclasses as doc_manual
from .. import modelo_pydantic as doc_pydantic
from ..contrato import ErrorIntegridad
from . import modelo_dataclasses, modelo_pydantic
from .casos_sinteticos import INCIDENCIA, entrada_documental, evidencia, fecha, mencion, resultado, salida


class Escenarios:
    def setUp(self):
        self.documental = self.modelo_doc.desde_datos(entrada_documental())

    def comprobar_datos_explicitos(self, esperados, observados, ruta=()):
        self.assertIs(type(observados), type(esperados), ruta)
        if isinstance(esperados, dict):
            for clave, esperado in esperados.items():
                ruta_campo = ruta + (clave,)
                self.assertIn(clave, observados, ruta_campo)
                self.comprobar_datos_explicitos(esperado, observados[clave], ruta_campo)
        elif isinstance(esperados, list):
            self.assertEqual(len(observados), len(esperados), ruta)
            for i, (esperado, observado) in enumerate(zip(esperados, observados)):
                self.comprobar_datos_explicitos(esperado, observado, ruta + (i,))
        else:
            self.assertEqual(observados, esperados, ruta)

    def ida_y_vuelta(self, resultado):
        datos = salida(resultado)
        original = self.modelo.desde_datos(deepcopy(datos), self.documental)
        serializado = self.modelo.a_json(original)
        # El JSON puede añadir campos omitidos que tienen valor por defecto.
        self.comprobar_datos_explicitos(datos, json.loads(serializado))
        reconstruido = self.modelo.desde_json(serializado, self.documental)
        self.assertEqual(reconstruido, original)
        unico, = reconstruido.resultados
        return unico

    def referencia(self, evidencia_clinica):
        ref = evidencia_clinica.referencia
        return ref.documento_id, ref.pagina, ref.elemento_id

    def test_a_negacion_y_no_encontrado(self):
        negacion = self.ida_y_vuelta(resultado(
            mencion("M1", [evidencia("D1", 1, "B1", "mencion", "fecha_hecho")],
                    polaridad="negada", valor="afección Alfa", fecha_hecho=fecha("3 de marzo de 2026", "dia")),
            estado="negacion_documentada",
        ))
        ausente = self.ida_y_vuelta(resultado(
            estado="no_encontrado", documentos=("D6",),
            motivo="Sin mención aplicable en los bloques evaluados de D6",
        ))
        self.assertEqual((negacion.id, negacion.variable_id), ("C1", "alfa"))
        self.assertEqual(negacion.definicion_ref, "seleccion-sintetica/alfa")
        self.assertEqual((negacion.evaluacion, negacion.estado), ("evaluada", "negacion_documentada"))
        unica, = negacion.menciones
        self.assertEqual((unica.polaridad, unica.sujeto, unica.rol), ("negada", "paciente", "candidato"))
        prueba, = unica.evidencias
        self.assertEqual(self.referencia(prueba), ("D1", 1, "B1"))
        self.assertEqual(prueba.fragmento, "El 3 de marzo de 2026 se descarta afección Alfa.")
        self.assertEqual((ausente.estado, ausente.menciones), ("no_encontrado", []))
        self.assertEqual(ausente.cobertura.documentos_evaluados, ["D6"])
        self.assertEqual(ausente.motivo, "Sin mención aplicable en los bloques evaluados de D6")

    def test_b_seleccion_temporal_pendiente(self):
        gamma = self.ida_y_vuelta(resultado(
            mencion("M1", [evidencia("D2", 1, "B1", "mencion", "fecha_hecho")],
                    valor=5, unidad="unidades", fecha_hecho=fecha("2024", "anio")),
            mencion("M2", [evidencia("D3", 2, "B1", "mencion", "fecha_hecho")],
                    valor=8, unidad="unidades", fecha_hecho=fecha("2025", "anio")),
            variable="gamma", documentos=("D2", "D3"), seleccion_temporal_pendiente=True,
        ))
        self.assertIs(gamma.seleccion_temporal_pendiente, True)
        self.assertEqual(gamma.estado, "respaldado")
        self.assertEqual([
            (m.valor, type(m.valor), m.unidad, m.fecha_hecho.expresion, m.fecha_hecho.precision,
             self.referencia(m.evidencias[0])) for m in gamma.menciones
        ], [(5, int, "unidades", "2024", "anio", ("D2", 1, "B1")),
            (8, int, "unidades", "2025", "anio", ("D3", 2, "B1"))])
        self.assertIsNone(gamma.ambito_temporal)

    def test_c_contradiccion_con_ambas_polaridades(self):
        alfa = self.ida_y_vuelta(resultado(
            mencion("M1", [evidencia("D3", 1, "B1", "mencion", "fecha_hecho")],
                    valor="afección Alfa", fecha_hecho=fecha("3 de marzo de 2026", "dia")),
            mencion("M2", [evidencia("D1", 1, "B1", "mencion", "fecha_hecho")],
                    polaridad="negada", valor="afección Alfa", fecha_hecho=fecha("3 de marzo de 2026", "dia")),
            estado="contradictorio", documentos=("D3", "D1"),
            ambito_temporal="valoración del 3 de marzo de 2026",
            relaciones=[{"tipo": "contradiccion", "primera_id": "M1", "segunda_id": "M2"}],
        ))
        self.assertEqual(alfa.estado, "contradictorio")
        self.assertEqual(alfa.ambito_temporal, "valoración del 3 de marzo de 2026")
        self.assertEqual([
            (m.id, m.polaridad, m.fecha_hecho.expresion, self.referencia(m.evidencias[0]))
            for m in alfa.menciones
        ], [("M1", "afirmada", "3 de marzo de 2026", ("D3", 1, "B1")),
            ("M2", "negada", "3 de marzo de 2026", ("D1", 1, "B1"))])
        relacion, = alfa.relaciones
        self.assertEqual(
            (relacion.tipo, relacion.primera_id, relacion.segunda_id), ("contradiccion", "M1", "M2")
        )

    def test_d_procedencia_de_diagnostico_y_fecha(self):
        alfa = self.ida_y_vuelta(resultado(mencion("M1", [
            evidencia("D1", 2, "B1", "mencion", fecha_documento=fecha("10 de junio de 2026", "dia")),
            evidencia("D2", 4, "B2", "fecha_hecho", fecha_documento=fecha("julio de 2020", "mes")),
        ], valor="afección Alfa", temporalidad="historica", fecha_hecho=fecha("6 de julio de 2020", "dia")),
            documentos=("D1", "D2"),
        ))
        candidato, = alfa.menciones
        self.assertEqual(candidato.temporalidad, "historica")
        self.assertEqual(
            (candidato.fecha_hecho.expresion, candidato.fecha_hecho.precision), ("6 de julio de 2020", "dia")
        )
        diagnostico, fecha_hecho = candidato.evidencias
        self.assertEqual(self.referencia(diagnostico), ("D1", 2, "B1"))
        self.assertEqual(diagnostico.aporta, ["mencion"])
        self.assertEqual(diagnostico.fecha_documento.expresion, "10 de junio de 2026")
        self.assertEqual(self.referencia(fecha_hecho), ("D2", 4, "B2"))
        self.assertEqual(fecha_hecho.aporta, ["fecha_hecho"])
        self.assertEqual(
            (fecha_hecho.fecha_documento.expresion, fecha_hecho.fecha_documento.precision), ("julio de 2020", "mes")
        )
        self.assertEqual(fecha_hecho.fragmento, "Fecha del diagnóstico de afección Alfa: 6 de julio de 2020.")

    def test_e_cobertura_parcial_e_insuficiencia(self):
        legible = resultado(
            mencion("M1", [evidencia("D4", 1, "B1", "mencion", "fecha_hecho")],
                    valor=5, unidad="unidades", fecha_hecho=fecha("2024", "anio")),
            variable="gamma", documentos=("D4",), ambito_temporal="2024",
        )
        insuficiente = resultado(
            variable="gamma", estado="ambiguo_o_insuficiente", documentos=("D4",),
            ambito_temporal="2025", motivo="La página pertinente para 2025 no se pudo leer",
        )
        for datos in (legible, insuficiente):
            datos["cobertura"]["incidencias"] = [deepcopy(INCIDENCIA)]
        legible, insuficiente = self.ida_y_vuelta(legible), self.ida_y_vuelta(insuficiente)
        self.assertEqual(legible.estado, "respaldado")
        candidato, = legible.menciones
        self.assertEqual(candidato.valor, 5)
        self.assertEqual(self.referencia(candidato.evidencias[0]), ("D4", 1, "B1"))
        self.assertEqual((insuficiente.estado, insuficiente.menciones), ("ambiguo_o_insuficiente", []))
        self.assertEqual(insuficiente.motivo, "La página pertinente para 2025 no se pudo leer")
        for evaluado in (legible, insuficiente):
            self.assertEqual(evaluado.cobertura.documentos_evaluados, ["D4"])
            incidencia, = evaluado.cobertura.incidencias
            self.assertEqual((incidencia.referencia.documento_id, incidencia.referencia.pagina), ("D4", 2))
            self.assertEqual(incidencia.efecto, "Página sin contenido evaluable")

    def test_contexto_y_evaluacion_independientes(self):
        sospecha = self.ida_y_vuelta(resultado(
            mencion("M1", [evidencia("D5", 1, "B1")], polaridad="sospechada"), documentos=("D5",),
        ))
        sin_definicion = self.ida_y_vuelta(resultado(
            estado=None, evaluacion="definicion_insuficiente", documentos=(), definicion_ref=None,
            motivo="Falta definición interpretable",
        ))
        self.assertEqual(sospecha.estado, "respaldado")
        self.assertEqual(sospecha.menciones[0].polaridad, "sospechada")
        self.assertEqual(sin_definicion.evaluacion, "definicion_insuficiente")
        self.assertIsNone(sin_definicion.estado)
        self.assertEqual(sin_definicion.menciones, [])

    def test_relaciones_de_repeticion_e_incertidumbre(self):
        for tipo in ("mismo_hecho", "incierta"):
            with self.subTest(tipo=tipo):
                gamma = self.ida_y_vuelta(resultado(
                    mencion("M1", [evidencia("D2", 1, "B1")], valor=5, unidad="unidades"),
                    mencion("M2", [evidencia("D4", 1, "B1")], rol="contextual"),
                    variable="gamma", documentos=("D2", "D4"),
                    relaciones=[{"tipo": tipo, "primera_id": "M1", "segunda_id": "M2"}],
                ))
                relacion, = gamma.relaciones
                self.assertEqual((relacion.tipo, relacion.primera_id, relacion.segunda_id), (tipo, "M1", "M2"))
                self.assertEqual([m.rol for m in gamma.menciones], ["candidato", "contextual"])
                self.assertEqual([self.referencia(m.evidencias[0]) for m in gamma.menciones],
                                 [("D2", 1, "B1"), ("D4", 1, "B1")])

    def test_rechaza_fragmento_inventado_o_vacio_en_bloque_existente(self):
        for fragmento in ("Cita inventada", "", " "):
            with self.subTest(fragmento=fragmento):
                cita = evidencia("D2", 4, "B2", fragmento=fragmento)
                datos = resultado(mencion("M1", [cita]), documentos=("D2",))
                with self.assertRaisesRegex(ErrorIntegridad, "cita clínica no coincide"):
                    self.modelo.desde_datos(salida(datos), self.documental)

    def test_conserva_los_cuatro_desenlaces_de_busqueda(self):
        for desenlace in ("terminada", "interrumpida", "truncada", "fallida"):
            with self.subTest(desenlace=desenlace):
                datos = resultado(estado="ambiguo_o_insuficiente", motivo="Evidencia insuficiente")
                datos["cobertura"]["desenlace_busqueda"] = desenlace
                validado = self.ida_y_vuelta(datos)
                self.assertEqual(validado.cobertura.desenlace_busqueda, desenlace)

    def test_rechaza_desenlace_desconocido(self):
        datos = resultado(estado="ambiguo_o_insuficiente", motivo="Evidencia insuficiente")
        datos["cobertura"]["desenlace_busqueda"] = "desconocido"
        with self.assertRaises((doc_manual.ErrorEstructura, ValidationError)):
            self.modelo.desde_datos(salida(datos), self.documental)

    def test_no_encontrado_exige_busqueda_terminada(self):
        for desenlace in (None, "interrumpida", "truncada", "fallida"):
            with self.subTest(desenlace=desenlace):
                datos = resultado(estado="no_encontrado", motivo="Sin menciones")
                datos["cobertura"]["desenlace_busqueda"] = desenlace
                with self.assertRaisesRegex(ErrorIntegridad, "búsqueda terminada"):
                    self.modelo.desde_datos(salida(datos), self.documental)

    def test_rechaza_referencias_inexistentes(self):
        base = resultado(mencion("M1", [evidencia("D2", 4, "B2")]), documentos=("D2",))
        ruta = ("resultados", 0, "menciones", 0, "evidencias", 0, "referencia")
        for campo, incorrecto in (("documento_id", "D999"), ("pagina", 9), ("elemento_id", "B1")):
            with self.subTest(campo=campo):
                datos = deepcopy(base)
                datos["menciones"][0]["evidencias"][0]["referencia"][campo] = incorrecto
                with self.assertRaises(ErrorIntegridad) as error:
                    self.modelo.desde_datos(salida(datos), self.documental)
                self.assertEqual(error.exception.ruta, ruta + (campo,))

        fuera_de_entrada = salida(base)
        fuera_de_entrada["entrada_documental_id"] = "E999"
        with self.assertRaises(ErrorIntegridad) as error:
            self.modelo.desde_datos(fuera_de_entrada, self.documental)
        self.assertEqual(error.exception.ruta, ("entrada_documental_id",))

        base["relaciones"] = [{"tipo": "incierta", "primera_id": "M1", "segunda_id": "M999"}]
        with self.assertRaises(ErrorIntegridad) as error:
            self.modelo.desde_json(json.dumps(salida(base)), self.documental)
        self.assertEqual(error.exception.ruta, ("resultados", 0, "relaciones", 0, "segunda_id"))

    def test_rechaza_evidencia_fuera_de_cobertura(self):
        for rol, estado in (("candidato", "respaldado"), ("contextual", "no_encontrado")):
            with self.subTest(rol=rol):
                datos = resultado(
                    mencion("M1", [evidencia("D1", 1, "B1")], rol=rol),
                    documentos=("D6",), estado=estado, motivo="Cobertura declarada en D6",
                )
                with self.assertRaisesRegex(ErrorIntegridad, "fuera de la cobertura") as error:
                    self.modelo.desde_datos(salida(datos), self.documental)
                self.assertEqual(
                    error.exception.ruta,
                    ("resultados", 0, "menciones", 0, "evidencias", 0, "referencia", "documento_id"),
                )

    def test_cobertura_admite_documentos_sin_evidencia_y_menciones_contextuales(self):
        alfa = self.ida_y_vuelta(resultado(
            mencion("M1", [evidencia("D7", 1, "B1")], rol="contextual", sujeto="familiar"),
            documentos=("D6", "D7"), estado="no_encontrado", motivo="Sin mención aplicable al paciente",
        ))
        self.assertEqual(alfa.estado, "no_encontrado")
        self.assertEqual(alfa.cobertura.documentos_evaluados, ["D6", "D7"])
        contextual, = alfa.menciones
        self.assertEqual((contextual.rol, contextual.sujeto), ("contextual", "familiar"))
        prueba, = contextual.evidencias
        self.assertEqual(self.referencia(prueba), ("D7", 1, "B1"))

    def test_sin_contenido_utilizable_es_insuficiencia(self):
        datos_doc = entrada_documental()
        documento = next(doc for doc in datos_doc["documentos"] if doc["id"] == "D4")
        documento["paginas"][0].update(estado="sin_texto_recuperado", elementos=[])
        datos_doc["documentos"] = [documento]
        datos_doc["estado_global"] = "sin_contenido_utilizable"
        documental = self.modelo_doc.desde_datos(datos_doc)

        datos = resultado(
            estado="no_encontrado", documentos=("D4",), motivo="Ninguna página aporta contenido evaluable",
        )
        datos["cobertura"]["incidencias"] = [deepcopy(INCIDENCIA)]
        with self.assertRaisesRegex(ErrorIntegridad, "sin contenido utilizable") as error:
            self.modelo.desde_datos(salida(datos), documental)
        self.assertEqual(error.exception.ruta, ("resultados", 0, "estado"))

        datos["estado"] = "ambiguo_o_insuficiente"
        datos["cobertura"]["documentos_evaluados"] = []
        insuficiente, = self.modelo.desde_datos(salida(datos), documental).resultados
        self.assertEqual(insuficiente.estado, "ambiguo_o_insuficiente")
        self.assertEqual(insuficiente.motivo, "Ninguna página aporta contenido evaluable")
        self.assertEqual(insuficiente.cobertura.documentos_evaluados, [])
        self.assertEqual(insuficiente.cobertura.incidencias, documental.incidencias)

    def test_rechaza_identificadores_duplicados(self):
        unica = mencion("M1", [evidencia("D1", 1, "B1")])
        simple = resultado(unica)
        variantes = (
            (salida(simple, deepcopy(simple)), ("resultados", 1, "id")),
            (salida(resultado(unica, deepcopy(unica))), ("resultados", 0, "menciones", 1, "id")),
        )
        for datos, ruta in variantes:
            with self.subTest(ruta=ruta):
                with self.assertRaises(ErrorIntegridad) as error:
                    self.modelo.desde_datos(datos, self.documental)
                self.assertEqual(error.exception.ruta, ruta)

    def test_rechaza_mencion_o_fecha_sin_evidencia(self):
        variantes = (
            (mencion("M1", []), "evidencias"),
            (mencion("M1", [evidencia("D1", 2, "B1")], fecha_hecho=fecha("2020", "anio")), "fecha_hecho"),
        )
        for candidato, campo in variantes:
            with self.subTest(campo=campo):
                with self.assertRaises(ErrorIntegridad) as error:
                    self.modelo.desde_datos(salida(resultado(candidato)), self.documental)
                self.assertEqual(error.exception.ruta, ("resultados", 0, "menciones", 0, campo))

    def test_rechaza_estados_sin_su_soporte_minimo(self):
        afirmada = mencion("M1", [evidencia("D1", 2, "B1")])
        variantes = (
            (resultado(), ("menciones",)),
            (resultado(afirmada, estado="negacion_documentada"), ("menciones",)),
            (resultado(afirmada, estado="contradictorio"), ("menciones",)),
            (resultado(estado="no_encontrado", motivo="Sin datos", documentos=()), ("cobertura",)),
            (resultado(afirmada, estado="no_encontrado", motivo="Sin datos"), ("menciones", 0, "rol")),
            (resultado(estado="ambiguo_o_insuficiente"), ("motivo",)),
            (resultado(afirmada, definicion_ref=None), ("definicion_ref",)),
            (resultado(estado="no_encontrado", evaluacion="definicion_insuficiente"), ("estado",)),
        )
        for datos, ruta in variantes:
            with self.subTest(estado=datos["estado"], ruta=ruta):
                with self.assertRaises(ErrorIntegridad) as error:
                    self.modelo.desde_datos(salida(datos), self.documental)
                self.assertEqual(error.exception.ruta, ("resultados", 0) + ruta)

    def test_rechaza_campos_desconocidos_y_tipo_incorrecto_sin_mostrar_valor(self):
        marca = "VALOR SINTÉTICO PARA EL DIAGNÓSTICO"
        for campo in ("raiz", "evidencia", "referencia", "tipo"):
            with self.subTest(campo=campo):
                datos = salida(resultado(mencion("M1", [evidencia("D1", 1, "B1")])))
                ruta_evidencia = ("resultados", 0, "menciones", 0, "evidencias", 0)
                evidencia_clinica = datos["resultados"][0]["menciones"][0]["evidencias"][0]
                if campo == "raiz":
                    datos["inesperado"] = marca
                    ruta = ("inesperado",)
                elif campo == "evidencia":
                    evidencia_clinica["inesperado"] = marca
                    ruta = ruta_evidencia + ("inesperado",)
                elif campo == "referencia":
                    evidencia_clinica["referencia"]["inesperado"] = marca
                    ruta = ruta_evidencia + ("referencia", "inesperado")
                else:
                    evidencia_clinica["referencia"]["pagina"] = marca
                    ruta = ruta_evidencia + ("referencia", "pagina")
                for cargar, carga in ((self.modelo.desde_datos, datos),
                                      (self.modelo.desde_json, json.dumps(datos))):
                    with self.subTest(lector=cargar.__name__):
                        with self.assertRaises(self.error_estructura) as error:
                            cargar(carga, self.documental)
                        self.assertNotIn(marca, str(error.exception))
                        self.assertNotIn(marca, repr(error.exception))
                        if isinstance(error.exception, ValidationError):
                            detalle, = error.exception.errors(include_input=False)
                            self.assertEqual(detalle["loc"], ruta)
                        else:
                            self.assertEqual(error.exception.ruta, ruta)


class TestDataclasses(Escenarios, unittest.TestCase):
    modelo = modelo_dataclasses
    modelo_doc = doc_manual
    error_estructura = doc_manual.ErrorEstructura


class TestPydantic(Escenarios, unittest.TestCase):
    modelo = modelo_pydantic
    modelo_doc = doc_pydantic
    error_estructura = ValidationError
