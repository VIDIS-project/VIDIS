import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from . import modelo_dataclasses, modelo_pydantic
from .contrato import ErrorIntegridad


def entrada_sintetica():
    archivo = Path(__file__).with_name("entrada_sintetica.json")
    return json.loads(archivo.read_text(encoding="utf-8"))


def entrada_con_rechazo():
    datos = entrada_sintetica()
    datos["documentos"].append({
        "id": "D3",
        "nombre_archivo": "truncado.pdf",
        "estado_validacion": "rechazado",
        "numero_paginas": None,
        "paginas": [],
    })
    datos["incidencias"].append({
        "motivo": "PDF sintético truncado",
        "efecto": "Archivo no admitido",
        "referencia": {"documento_id": "D3"},
    })
    return datos


def asignar(datos, ruta, valor):
    registro = datos
    for segmento in ruta[:-1]:
        registro = registro[segmento]
    registro[ruta[-1]] = valor


class Escenarios:
    def comprobar_error_estructura(self, error, ruta, codigo_pydantic, mensaje_manual):
        if isinstance(error, ValidationError):
            detalle, = error.errors(include_input=False)
            self.assertEqual(detalle["type"], codigo_pydantic)
            self.assertEqual(detalle["loc"], ruta)
        else:
            self.assertIn(mensaje_manual, str(error))
            self.assertEqual(error.ruta, ruta)

    def test_1_caso_valido_y_fallo_localizado(self):
        entrada = self.modelo.desde_datos(entrada_sintetica())
        primero, segundo = entrada.documentos
        self.assertEqual([primero.id, segundo.id], ["D1", "D2"])
        self.assertEqual([primero.nombre_archivo, segundo.nombre_archivo], ["informe.pdf"] * 2)
        self.assertEqual(primero.estado_validacion, "admitido")
        self.assertEqual(primero.numero_paginas, 3)
        self.assertEqual([pagina.numero for pagina in primero.paginas], [1, 2, 3])
        self.assertEqual([pagina.numero for pagina in segundo.paginas], [1])

        inicial, fallida, final = primero.paginas
        texto, descripcion = inicial.elementos
        self.assertEqual((texto.id, texto.clase, texto.orden), ("B1", "texto", 1))
        self.assertEqual(texto.contenido, "Texte synthétique : été, garçon, cœur.")
        self.assertEqual((descripcion.id, descripcion.clase), ("B2", "descripcion"))
        self.assertEqual(descripcion.localizador, "casilla inferior")
        self.assertEqual(inicial.estado, "recuperacion_limitada")
        self.assertEqual(final.elementos[0].contenido, "DOCUMENTO ALFA 003")
        self.assertEqual(segundo.paginas[0].elementos[0].contenido, texto.contenido)
        self.assertEqual(segundo.paginas[0].elementos[0].id, "B1")

        localizada, error = entrada.incidencias
        self.assertEqual(localizada.referencia.elemento_id, descripcion.id)
        self.assertEqual(localizada.referencia.region, descripcion.localizador)
        self.assertEqual(entrada.estado_global, "procesado_con_incidencias")
        self.assertEqual(fallida.estado, "error_de_procesamiento")
        self.assertEqual(fallida.elementos, [])
        self.assertEqual((error.referencia.documento_id, error.referencia.pagina), ("D1", 2))
        self.assertIsNone(error.referencia.elemento_id)
        self.assertEqual(error.motivo, "Fallo de procesamiento simulado")

    def test_2_numero_de_pagina_como_cadena(self):
        datos = entrada_sintetica()
        datos["documentos"][0]["paginas"][1]["numero"] = "2"
        with self.assertRaises(self.error_estructura) as capturado:
            self.modelo.desde_datos(datos)
        self.comprobar_error_estructura(
            capturado.exception, ("documentos", 0, "paginas", 1, "numero"),
            "int_type", "se esperaba int",
        )

    def test_3_referencia_a_elemento_inexistente(self):
        for documento, pagina, elemento in (("D1", 1, "B999"), ("D2", 1, "B2")):
            # La segunda variante comprueba que B2, existente en D1, no resuelve en D2.
            with self.subTest(documento=documento, pagina=pagina, elemento=elemento):
                datos = entrada_sintetica()
                datos["incidencias"][0]["referencia"].update(
                    documento_id=documento, pagina=pagina, elemento_id=elemento
                )
                with self.assertRaisesRegex(ErrorIntegridad, "elemento inexistente") as capturado:
                    self.modelo.desde_datos(datos)
                self.assertEqual(
                    capturado.exception.ruta, ("incidencias", 0, "referencia", "elemento_id")
                )

    def test_4_identificador_duplicado_en_su_ambito(self):
        duplicados = (
            (("documentos", 1, "id"), "D1", "documento duplicado"),
            (("documentos", 0, "paginas", 1, "numero"), 1, "página duplicada"),
            (("documentos", 0, "paginas", 0, "elementos", 1, "id"), "B1", "elemento duplicado"),
        )
        for ruta, valor, motivo in duplicados:
            with self.subTest(motivo=motivo):
                datos = entrada_sintetica()
                asignar(datos, ruta, valor)
                with self.assertRaisesRegex(ErrorIntegridad, motivo) as capturado:
                    self.modelo.desde_datos(datos)
                self.assertEqual(capturado.exception.ruta, ruta)

    def test_5_serializacion_y_reconstruccion(self):
        esperado = entrada_sintetica()
        original = self.modelo.desde_datos(entrada_sintetica())
        serializado = self.modelo.a_json(original)
        self.assertEqual(json.loads(serializado), esperado)
        reconstruido = self.modelo.desde_json(serializado)
        self.assertEqual(reconstruido, original)
        self.assertEqual(json.loads(self.modelo.a_json(reconstruido)), esperado)

    def test_6_propiedades_desconocidas(self):
        rutas = (
            ("campo_inesperado",),
            ("documentos", 0, "campo_inesperado"),
            ("documentos", 0, "paginas", 0, "campo_inesperado"),
            ("documentos", 0, "paginas", 0, "elementos", 0, "campo_inesperado"),
            ("incidencias", 0, "campo_inesperado"),
            ("incidencias", 0, "referencia", "campo_inesperado"),
        )
        valor = "VALOR SINTÉTICO DE PROPIEDAD DESCONOCIDA"
        for ruta in rutas:
            datos = entrada_sintetica()
            asignar(datos, ruta, valor)
            for cargar, carga in (
                (self.modelo.desde_datos, datos),
                (self.modelo.desde_json, json.dumps(datos, ensure_ascii=False)),
            ):
                with self.subTest(ruta=ruta, lector=cargar.__name__):
                    with self.assertRaises(self.error_estructura) as capturado:
                        cargar(carga)
                    self.comprobar_error_estructura(
                        capturado.exception, ruta, "extra_forbidden", "propiedad desconocida"
                    )
                    self.assertNotIn(valor, str(capturado.exception))

    def test_7_documento_rechazado_con_elementos(self):
        variantes = (("texto", "contenido_disponible"), ("descripcion", "sin_texto_recuperado"))
        contenido = "CONTENIDO SINTÉTICO ATRIBUIDO"
        for clase, estado in variantes:
            datos = entrada_con_rechazo()
            documento = datos["documentos"][2]
            documento["numero_paginas"] = 1
            documento["paginas"] = [{
                "numero": 1,
                "naturaleza": "mixto",
                "estado": estado,
                "elementos": [{
                    "id": "B1",
                    "clase": clase,
                    "contenido": contenido,
                    "localizador": "cabecera",
                }],
            }]
            for cargar, carga in (
                (self.modelo.desde_datos, datos),
                (self.modelo.desde_json, json.dumps(datos)),
            ):
                with self.subTest(clase=clase, lector=cargar.__name__):
                    with self.assertRaisesRegex(ErrorIntegridad, "documento rechazado") as capturado:
                        cargar(carga)
                    self.assertEqual(
                        capturado.exception.ruta, ("documentos", 2, "paginas", 0, "elementos")
                    )
                    self.assertNotIn(contenido, str(capturado.exception))

    def test_8_documento_rechazado_sin_elementos_con_motivo(self):
        entrada = self.modelo.desde_datos(entrada_con_rechazo())
        self.assertEqual([documento.id for documento in entrada.documentos], ["D1", "D2", "D3"])
        rechazado = entrada.documentos[2]
        self.assertEqual(rechazado.estado_validacion, "rechazado")
        self.assertEqual(rechazado.paginas, [])

        incidencia = entrada.incidencias[2]
        self.assertEqual(incidencia.referencia.documento_id, rechazado.id)
        self.assertIsNone(incidencia.referencia.pagina)
        self.assertEqual(incidencia.motivo, "PDF sintético truncado")
        self.assertEqual(incidencia.efecto, "Archivo no admitido")
        self.assertEqual(entrada.documentos[0].paginas[2].elementos[0].contenido, "DOCUMENTO ALFA 003")
        self.assertEqual(
            entrada.documentos[1].paginas[0].elementos[0].contenido,
            "Texte synthétique : été, garçon, cœur.",
        )

    def test_9_diagnostico_omite_el_valor_invalido(self):
        datos = entrada_sintetica()
        valor = "MARCADOR SINTÉTICO EN EL CAMPO INCORRECTO"
        ruta = ("documentos", 0, "paginas", 0, "numero")
        asignar(datos, ruta, valor)
        with self.assertRaises(self.error_estructura) as capturado:
            self.modelo.desde_datos(datos)
        self.comprobar_error_estructura(capturado.exception, ruta, "int_type", "se esperaba int")
        self.assertNotIn(valor, str(capturado.exception))


class TestDataclasses(Escenarios, unittest.TestCase):
    modelo = modelo_dataclasses
    error_estructura = modelo_dataclasses.ErrorEstructura


class TestPydantic(Escenarios, unittest.TestCase):
    modelo = modelo_pydantic
    error_estructura = ValidationError
