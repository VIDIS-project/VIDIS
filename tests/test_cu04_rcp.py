import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf

from src.cu04.contracts import ErrorIntegridad, clinico, documental, preparacion
from src.cu04.doc import leer_pdf_digital
from src.cu04.rcp import preparar, verificar_preparacion
from src.ocr_benchmark.pdf import EngineError


def campo(id_campo, tipo, variable_id=None, **configuracion):
    return {
        "id": id_campo,
        "kind": tipo,
        "variable_id": variable_id or id_campo,
        "rule_ref": f"sintetico/{id_campo}",
        **configuracion,
    }


def mencion(valor, **contexto):
    return {"rol": "candidato", "polaridad": "afirmada", "sujeto": "paciente",
            "valor": valor, **contexto}


def resultado(variable, *menciones, estado="respaldado", **contexto):
    return {
        "id": f"C_{variable}", "variable_id": variable, "definicion_ref": f"sintetico/{variable}",
        "estado": estado, "menciones": list(menciones),
        "cobertura": {"documentos_evaluados": ["D1"], "desenlace_busqueda": "terminada"},
        **contexto,
    }


def entregas(*resultados):
    bloques = []
    for variable in resultados:
        for i, candidato in enumerate(variable["menciones"], 1):
            id_bloque = f"B{len(bloques) + 1}"
            hecho = "Se descarta" if candidato["polaridad"] == "negada" else "Se documenta"
            fragmento = f"{id_bloque}. {hecho} {candidato['valor']} para {variable['variable_id']}."
            bloques.append({"id": id_bloque, "clase": "texto", "contenido": fragmento})
            candidato.update(id=f"M{i}", evidencias=[{
                "referencia": {"documento_id": "D1", "pagina": 1, "elemento_id": id_bloque},
                "fragmento": fragmento, "aporta": ["mencion"],
            }])
    if not bloques:
        bloques.append({"id": "B1", "clase": "texto", "contenido": "Contenido sintético sin el dato."})
    entrada = documental.desde_datos({
        "id": "E1", "estado_global": "procesado_sin_incidencias_detectadas", "incidencias": [],
        "documentos": [{"id": "D1", "nombre_archivo": "sintetico.pdf", "estado_validacion": "admitido",
                        "numero_paginas": 1, "paginas": [{"numero": 1, "naturaleza": "digital",
                        "estado": "contenido_disponible", "elementos": bloques}]}],
    })
    salida = clinico.desde_datos({"entrada_documental_id": "E1", "resultados": list(resultados)}, entrada)
    return entrada, salida


def ejecutar(campos, *resultados):
    entrada, clinica = entregas(*resultados)
    salida, _ = preparar(entrada, clinica, {"version": 2, "dictionary_ref": "diccionario-sintetico",
                                             "fields": campos})
    return salida


class PreparacionRedcapTest(unittest.TestCase):
    def test_ds01_ca09_ca10_conservan_alternativas_tras_verificar_json(self):
        alfa = campo("alfa_estado", "dropdown", options={"11": "Confirmada", "22": "Sospechada",
                      "99": "No encontrado"}, matches={"alfa": 11}, absence_codes=[99],
                      absence={"code": 99, "rule_ref": "DS-01/ausencia"})
        gamma = campo("gamma_valor", "number", minimum=0, maximum=100, unit="u")
        for regla, estado, temporal, alternativas in (
            (alfa, "contradictorio", False, [
                ("Alfa", "afirmada", None, "Se confirma afección Alfa."),
                ("Alfa", "negada", None, "Se descarta afección Alfa."),
            ]),
            (gamma, "respaldado", True, [
                (5, "afirmada", "2024", "Gamma de 5 u en 2024."),
                (8, "afirmada", "2025", "Gamma de 8 u en 2025."),
            ]),
        ):
            with self.subTest(campo=regla["id"]):
                variable = regla["id"]
                motivo = "Selección temporal pendiente" if temporal else "Afirmación y negación de Alfa"
                docs, cli = entregas(resultado(
                    variable, *(mencion(valor, polaridad=polaridad) for valor, polaridad, _, _ in alternativas),
                    id="C1", estado=estado, seleccion_temporal_pendiente=temporal, motivo=motivo,
                    ambito_temporal="ámbito solicitado",
                ))
                datos_doc, datos_cli = docs.model_dump(), cli.model_dump()
                menciones = datos_cli["resultados"][0]["menciones"]
                for i, (_, _, fecha, cita) in enumerate(alternativas):
                    datos_doc["documentos"][0]["paginas"][0]["elementos"][i]["contenido"] = cita
                    menciones[i]["evidencias"][0]["fragmento"] = cita
                    if fecha:
                        menciones[i].update(unidad="u", fecha_hecho={"expresion": fecha, "precision": "anio"})
                        menciones[i]["evidencias"][0]["aporta"].append("fecha_hecho")
                docs = documental.desde_datos(datos_doc)
                cli = clinico.desde_datos(datos_cli, docs)
                cfg = {"version": 2, "dictionary_ref": "DS-01", "fields": [regla]}
                preparada, revision = preparar(docs, cli, cfg)
                verificada = verificar_preparacion(preparacion.a_json(preparada), docs, cli, cfg)
                destino, = verificada.campos
                self.assertEqual((destino.estado_preparacion, destino.valor_preparado, destino.incorporacion.estado),
                                 ("pendiente", None, "pendiente"))
                self.assertEqual([(o.resultado_id, o.mencion_id) for o in destino.origenes],
                                 [("C1", "M1"), ("C1", "M2")])
                self.assertEqual(destino.incidencias[0].motivo, motivo)
                self.assertEqual(verificada.clinica, cli)
                self.assertEqual([e["fragmento"] for e in revision[0]["evidencias"]],
                                 [alternativa[3] for alternativa in alternativas])
                self.assertEqual([m.fecha_hecho.model_dump() if m.fecha_hecho else None
                                  for m in verificada.clinica.resultados[0].menciones],
                                 [{"expresion": f, "precision": "anio"} if f else None
                                  for _, _, f, _ in alternativas])

    def test_ds01_ca20_conserva_cobertura_con_y_sin_candidato_verificable(self):
        gamma = campo("gamma_valor", "number", minimum=0, maximum=100, unit="u")
        cfg = {"version": 2, "dictionary_ref": "DS-01", "fields": [gamma, campo("otro", "number")]}
        for estado_pagina, con_candidato in (
            ("error_de_procesamiento", False), ("error_de_procesamiento", True),
            ("sin_texto_recuperado", True), ("recuperacion_limitada", True),
        ):
            with self.subTest(pagina=estado_pagina, candidato=con_candidato):
                if con_candidato:
                    gamma_cli = resultado("gamma_valor", mencion(5, unidad="u"), id="C1")
                else:
                    gamma_cli = resultado("gamma_valor", id="C1", estado="ambiguo_o_insuficiente",
                                          motivo="No se pudo verificar la cita de Gamma.")
                docs, cli = entregas(gamma_cli, resultado("otro", mencion(2)))
                datos_doc, datos_cli = docs.model_dump(), cli.model_dump()
                d1 = datos_doc["documentos"][0]
                otro_bloque = d1["paginas"][0]["elementos"].pop()
                d2 = {**d1, "id": "D2", "paginas": [{**d1["paginas"][0], "elementos": [otro_bloque]}]}
                datos_doc["documentos"].append(d2)
                independiente = datos_cli["resultados"][1]
                independiente["cobertura"]["documentos_evaluados"] = ["D2"]
                independiente["menciones"][0]["evidencias"][0]["referencia"]["documento_id"] = "D2"
                d1["numero_paginas"] = 2
                d1["paginas"].append({
                    "numero": 2, "naturaleza": "escaneado", "estado": estado_pagina,
                    "elementos": [{"id": "B1", "clase": "texto", "contenido": "Lectura parcial"}]
                    if estado_pagina == "recuperacion_limitada" else [],
                })
                if estado_pagina == "error_de_procesamiento":
                    incidencia = {"motivo": "No se pudo leer la página", "efecto": "Cobertura parcial",
                                  "referencia": {"documento_id": "D1", "pagina": 2, "region": "pagina_completa"}}
                    datos_doc.update(estado_global="procesado_con_incidencias", incidencias=[incidencia])
                    if not con_candidato:
                        datos_cli["resultados"][0]["cobertura"]["incidencias"] = [incidencia]
                docs = documental.desde_datos(datos_doc)
                cli = clinico.desde_datos(datos_cli, docs)
                salida, _ = preparar(docs, cli, cfg)
                salida = verificar_preparacion(preparacion.a_json(salida), docs, cli, cfg)
                preparado, otro = salida.campos
                self.assertEqual((preparado.estado_preparacion, preparado.valor_preparado,
                                  preparado.incorporacion.estado),
                                 ("validado" if con_candidato else "pendiente",
                                  5 if con_candidato else None, "pendiente"))
                self.assertEqual((otro.valor_preparado, otro.incidencias), (2, []))
                motivos = [i.motivo for i in preparado.incidencias]
                self.assertTrue(any("D1/p2" in motivo for motivo in motivos))
                if estado_pagina == "error_de_procesamiento":
                    self.assertEqual(sum("No se pudo leer la página" in m for m in motivos), 1)
                    self.assertTrue(any("pagina_completa" in m and "Cobertura parcial" in m for m in motivos))
                if not con_candidato:
                    self.assertIn("No se pudo verificar la cita de Gamma.", motivos)
                self.assertEqual(salida.clinica, cli)
                self.assertEqual(preparado.origenes[0].mencion_id, "M1" if con_candidato else None)

    def test_ca20_busqueda_truncada_aislada_y_cita_inventada_rechazada(self):
        cfg = {"version": 2, "dictionary_ref": "DS-01", "fields": [
            campo("gamma_valor", "number", unit="u"), campo("otro", "number"),
        ]}
        docs, cli = entregas(resultado("gamma_valor", mencion(5, unidad="u"),
                                       cobertura={"documentos_evaluados": ["D1"], "desenlace_busqueda": "truncada"},
                                       motivo="Bloques no evaluados (D1/p1/B2)"),
                             resultado("otro", mencion(2)))
        salida, _ = preparar(docs, cli, cfg)
        gamma, otro = salida.campos
        self.assertEqual((gamma.valor_preparado, otro.valor_preparado, otro.incidencias), (5, 2, []))
        self.assertTrue(any("truncada" in i.motivo for i in gamma.incidencias))
        self.assertTrue(any("D1/p1/B2" in i.motivo for i in gamma.incidencias))
        adulterada = cli.model_copy(deep=True)
        adulterada.resultados[0].menciones[0].evidencias[0].fragmento = "Cita inventada."
        with self.assertRaises(ErrorIntegridad):
            preparar(docs, adulterada, cfg)

    def test_ds01_ca11_ca12_ca21_detalle_literal_y_reglas_independientes(self):
        condicion = "[alfa_presente] = '1'"
        adicional = {"rule_ref": "DS-01/incorporar-detalle", "expression": condicion}
        sin_adicional = {"rule_ref": "DS-01/sin-regla-adicional", "additional_rule": "no_aplica"}
        presencia = campo("alfa_presente", "yesno", "alfa", options={"1": "Sí", "0": "No"},
                          matches={"Alfa": 1}, negated_matches={"Alfa": 0}, incorporation=sin_adicional)
        for criterio, estado, regla, codigo, visible, decision in (
            ("CA11", "respaldado", adicional, 1, "cumplida", "proponible"),
            ("CA12", "negacion_documentada", adicional, 0, "incumplida", "excluida"),
            ("CA12", "no_encontrado", adicional, None, "no_evaluable", "pendiente"),
            ("CA12", "contradictorio", adicional, None, "no_evaluable", "pendiente"),
            ("CA21", "negacion_documentada", None, 0, "incumplida", "pendiente"),
            ("CA21", "respaldado", None, 1, "cumplida", "pendiente"),
            ("CA21", "respaldado", sin_adicional, 1, "cumplida", "proponible"),
        ):
            with self.subTest(criterio=criterio, estado=estado, regla=regla):
                detalle = campo("alfa_detalle", "text", max_length=40, visibility=condicion,
                                incorporation=regla)
                afirmada, negada = mencion("Alfa"), mencion("Alfa", polaridad="negada")
                menciones = {"respaldado": [afirmada], "negacion_documentada": [negada],
                             "no_encontrado": [], "contradictorio": [afirmada, negada]}
                docs, cli = entregas(
                    resultado("alfa", *menciones[estado], id="C1", estado=estado, motivo="Evaluación de Alfa"),
                    resultado("alfa_detalle", mencion("Detalle sintético"), id="C2"),
                )
                cfg = {"version": 2, "dictionary_ref": "DS-01", "fields": [presencia, detalle]}
                salida, _ = preparar(docs, cli, cfg)
                salida = verificar_preparacion(preparacion.a_json(salida), docs, cli, cfg)
                alfa, texto = salida.campos
                self.assertEqual(alfa.valor_preparado, codigo)
                self.assertEqual(alfa.incorporacion.estado, "proponible" if codigo is not None else "pendiente")
                self.assertEqual((texto.estado_preparacion, texto.valor_preparado, texto.incorporacion.estado),
                                 ("validado", "Detalle sintético", decision))
                self.assertEqual((texto.origenes[0].resultado_id, texto.origenes[0].mencion_id), ("C2", "M1"))
                self.assertEqual(salida.clinica, cli)
                self.assertEqual([d.tipo for d in texto.dependencias],
                                 ["visibilidad", "incorporacion"] if regla == adicional else ["visibilidad"])
                self.assertEqual(texto.dependencias[0].estado, visible)
                if regla == adicional:
                    dependencia = texto.dependencias[1]
                    self.assertEqual((dependencia.regla_ref, dependencia.estado), (regla["rule_ref"], visible))
                self.assertEqual(texto.incorporacion.regla_adicional,
                                 "condicional" if regla == adicional else "no_aplica" if regla else "ausente")

    def test_texto_literal_requiere_correspondencia_limite_y_tipo(self):
        for valor, limite, referencia, esperado in (
            (" " + "Á" * 38 + " ", 40, "DS-01/detalle", "validado"),
            ("A" * 41, 40, "DS-01/detalle", "incompatible"),
            (5, 40, "DS-01/detalle", "incompatible"),
            ("Detalle sintético", None, "DS-01/detalle", "pendiente"),
            ("Detalle sintético", 40, None, "pendiente"),
        ):
            with self.subTest(valor=valor, limite=limite, referencia=referencia):
                definicion = campo("alfa_detalle", "text", max_length=limite, rule_ref=referencia)
                salida = ejecutar([definicion], resultado("alfa_detalle", mencion(valor)))
                preparado, = salida.campos
                self.assertEqual((preparado.estado_preparacion, preparado.valor_preparado),
                                 (esperado, valor if esperado == "validado" else None))

    def test_m5_pagina_con_texto_en_imagen_impide_codificar_ausencia(self):
        with TemporaryDirectory() as temporal, pymupdf.open() as pdf, pymupdf.open() as original_imagen:
            pdf.new_page().insert_text((50, 50), "Medida independiente: 5")
            pagina_imagen = original_imagen.new_page(width=200, height=100)
            pagina_imagen.insert_text((20, 40), "Alfa consta")
            pagina = pdf.new_page()
            pagina.insert_image(pymupdf.Rect(40, 40, 240, 140), pixmap=pagina_imagen.get_pixmap())
            ruta = Path(temporal) / "dos-paginas-sinteticas.pdf"
            pdf.save(ruta)
            with patch("src.cu04.doc._OCRLocal._paddle",
                       side_effect=EngineError("Error durante la inferencia local de Paddle")), \
                 patch("src.cu04.doc._OCRLocal._tesseract",
                       side_effect=EngineError("Tesseract terminó con un error")):
                entrada = leer_pdf_digital(ruta, single_patient=True)

        legible, no_recuperada = entrada.documentos[0].paginas
        self.assertEqual(no_recuperada.estado, "sin_texto_recuperado")
        self.assertEqual(len(entrada.incidencias), 2)
        self.assertTrue(all(i.referencia.documento_id == "D1" and i.referencia.pagina == 2
                            for i in entrada.incidencias))
        bloque, = legible.elementos
        ausencia = resultado("alfa", estado="no_encontrado", motivo="Búsqueda declarada terminada.")
        independiente = resultado("medida", mencion(5, id="M1", evidencias=[{
            "referencia": {"documento_id": "D1", "pagina": legible.numero, "elemento_id": bloque.id},
            "fragmento": bloque.contenido, "aporta": ["mencion"],
        }]))
        cli = clinico.desde_datos(
            {"entrada_documental_id": entrada.id, "resultados": [ausencia, independiente]}, entrada,
        )
        cfg = {"version": 2, "dictionary_ref": "sintetico", "fields": [
            campo("alfa", "dropdown", options={"555": "Sin registrar"}, absence_codes=[555],
                  absence={"code": 555, "rule_ref": "sintetico/ausencia"},
                  incorporation={"rule_ref": "sintetico/inc", "additional_rule": "no_aplica"}),
            campo("medida", "number"),
        ]}
        salida, _ = preparar(entrada, cli, cfg)
        alfa, medida = salida.campos
        self.assertEqual((alfa.estado_preparacion, alfa.valor_preparado, alfa.incorporacion.estado),
                         ("pendiente", None, "pendiente"))
        self.assertEqual((medida.estado_preparacion, medida.valor_preparado), ("validado", 5))
        self.assertTrue(any("Tesseract" in i.motivo and "D1/p2/pagina_completa" in i.motivo
                            for i in medida.incidencias))

    def test_a1_exige_autorizacion_del_diccionario_y_excluye_las_opciones_binarias(self):
        casos = [
            ("yesno", 0, {"0": "Negativo", "1": "Positivo"}, {}),
            ("yesno", 9, {"9": "A", "3": "B"}, {"absence_codes": [9]}),
            ("dropdown", 87, {"87": "Sin registrar"}, {}),
            ("dropdown", 87, {"87": "Categoría A"}, {"absence_codes": [87], "matches": {"A": 87}}),
            ("radio", 87, {"87": "Categoría A"}, {"absence_codes": [87], "negated_matches": {"A": 87}}),
        ]
        for tipo, codigo, opciones, autorizacion in casos:
            with self.subTest(tipo=tipo, codigo=codigo):
                regla = campo("destino", tipo, options=opciones, **autorizacion,
                              absence={"code": codigo, "rule_ref": "sintetico/ausencia"})
                silencio = resultado("destino", estado="no_encontrado", motivo="Búsqueda terminada.")
                campo_rcp, = ejecutar([regla], silencio).campos
                self.assertEqual((campo_rcp.estado_preparacion, campo_rcp.valor_preparado),
                                 ("incompatible", None))

    def test_a4_consumo_v2_exige_verificacion_con_doc_cli_y_configuracion(self):
        entrada, cli = entregas(resultado("n", mencion(5)))
        config = {"version": 2, "dictionary_ref": "sintetico", "fields": [campo("n", "number")]}
        salida, _ = preparar(entrada, cli, config)
        serializada = preparacion.a_json(salida)
        for lector, datos in ((preparacion.desde_json, serializada),
                              (preparacion.desde_datos, json.loads(serializada))):
            with self.subTest(lector=lector.__name__), self.assertRaisesRegex(ErrorIntegridad, "verificar_preparacion"):
                lector(datos, cli)
        self.assertEqual(verificar_preparacion(serializada, entrada, cli, config), salida)
        self.assertEqual(verificar_preparacion(json.loads(serializada), entrada, cli, config), salida)
        otro_diccionario = {**config, "dictionary_ref": "otro"}
        with self.assertRaisesRegex(ErrorIntegridad, "configuración efectiva"):
            verificar_preparacion(serializada, entrada, cli, otro_diccionario)
        with self.assertRaises(ErrorIntegridad):
            verificar_preparacion(serializada, entrada.model_copy(update={"id": "otra-entrada"}), cli, config)
        _, otra_clinica = entregas(resultado("n", mencion(6)))
        with self.assertRaises(ErrorIntegridad):
            verificar_preparacion(serializada, entrada, otra_clinica, config)

    def test_m5_incidencia_doc_omitida_por_cli_bloquea_codigo_dentro_o_fuera_de_la_cobertura(self):
        entrada, cli = entregas(resultado("alfa", estado="no_encontrado", motivo="Búsqueda terminada."),
                                resultado("otro", mencion(5)))
        definiciones = [campo("alfa", "dropdown", options={"555": "Sin registrar"}, absence_codes=[555],
                             absence={"code": 555, "rule_ref": "sintetico/ausencia"}), campo("otro", "number")]
        cfg = {"version": 2, "dictionary_ref": "sintetico", "fields": definiciones}
        sin_incidencia, _ = preparar(entrada, cli, cfg)
        self.assertEqual(sin_incidencia.campos[0].valor_preparado, 555)
        for referencia in ({"documento_id": "D1", "pagina": 1}, {"documento_id": "D2"}, None):
            with self.subTest(referencia=referencia):
                datos = entrada.model_dump()
                datos["documentos"].append({**datos["documentos"][0], "id": "D2", "nombre_archivo": "auxiliar.pdf"})
                datos.update(estado_global="procesado_con_incidencias", incidencias=[
                    {"motivo": "Lectura limitada", "efecto": "Pertinencia desconocida", "referencia": referencia}])
                docs = documental.desde_datos(datos)
                salida, _ = preparar(docs, cli, cfg)
                alfa, otro = salida.campos
                self.assertEqual((alfa.estado_preparacion, alfa.valor_preparado), ("pendiente", None))
                self.assertEqual(otro.valor_preparado, 5)

    def test_a1_no_reutiliza_codigo_de_afirmacion_o_negacion_para_silencio(self):
        for codigo in (0, 1):
            with self.subTest(codigo=codigo):
                definicion = campo("alfa", "yesno", options={"0": "No", "1": "Sí"},
                                   matches={"Alfa": 1}, negated_matches={"Alfa": 0},
                                   absence={"code": codigo, "rule_ref": "sintetico/ausencia"})
                silencio = resultado("alfa", estado="no_encontrado", motivo="Búsqueda completa.")
                salida = ejecutar([definicion], silencio, resultado("otro", mencion(5)))
                preparado, = salida.campos
                self.assertEqual(preparado.estado_preparacion, "incompatible")
                self.assertIsNone(preparado.valor_preparado)
                self.assertEqual(preparado.incidencias[0].tipo, "validacion")

    def test_a2_ausencia_requiere_contenido_evaluable_en_documentos_declarados(self):
        definicion = campo("alfa", "dropdown", options={"555": "Sin registrar"}, absence_codes=[555],
                           absence={"code": 555, "rule_ref": "sintetico/ausencia"})
        silencio = resultado("alfa", estado="no_encontrado", motivo="Ámbito sintético.")
        entrada, salida_cli = entregas(silencio)
        configuracion = {"version": 2, "dictionary_ref": "sintetico", "fields": [definicion]}
        for estado_documento in ("rechazado", "admitido"):
            with self.subTest(estado_documento=estado_documento):
                datos_doc = entrada.model_dump()
                datos_doc["documentos"].append({"id": "D2", "nombre_archivo": "sin-texto.pdf",
                                                "estado_validacion": estado_documento, "paginas": []})
                docs = documental.desde_datos(datos_doc)
                datos_cli = salida_cli.model_dump()
                datos_cli["resultados"][0]["cobertura"]["documentos_evaluados"] = ["D2"]
                resultado_cli = clinico.desde_datos(datos_cli, docs)
                salida, _ = preparar(docs, resultado_cli, configuracion)
                campo_alfa, = salida.campos
                self.assertEqual((campo_alfa.estado_preparacion, campo_alfa.valor_preparado), ("pendiente", None))
                self.assertIn("cobertura", campo_alfa.incidencias[0].motivo.lower())

    def test_a3_igualdad_numerica_activa_o_excluye_incorporacion_por_valor(self):
        for operador, esperado in (("=", "proponible"), ("!=", "excluida")):
            with self.subTest(operador=operador):
                regla = f"[medida] {operador} '123.0'"
                salida = ejecutar([campo("medida", "number"), campo(
                    "fecha", "date_dmy", incorporation={"rule_ref": "sintetico/inc", "expression": regla})],
                    resultado("medida", mencion(123)), resultado("fecha", mencion("29/02/2000")))
                self.assertEqual(salida.campos[1].incorporacion.estado, esperado)

    def test_a4_verifica_origenes_por_codigo_y_completitud_con_configuracion_efectiva(self):
        definicion = campo("uso", "checkbox", options={"2": "Registro", "6": "Revisión", "8": "Archivo"},
                           matches={"Registro": 2, "Revisión": 6},
                           incorporation={"rule_ref": "sintetico/inc", "additional_rule": "no_aplica"})
        entrada, cli = entregas(resultado("uso", mencion("Registro"), mencion("Revisión")))
        config = {"version": 2, "dictionary_ref": "sintetico", "fields": [definicion]}
        salida, _ = preparar(entrada, cli, config)
        verificar_preparacion(salida, entrada, cli, config)
        intercambio = salida.model_copy(deep=True)
        opcion_2, opcion_6, _ = intercambio.campos[0].opciones
        opcion_2.origenes, opcion_6.origenes = opcion_6.origenes, opcion_2.origenes

        incompleta = salida.model_copy(deep=True)
        incompleta.campos[0].opciones.pop()
        incompleta.campos[0].incorporacion.estado = "proponible"
        for alteracion, editada in (("orígenes intercambiados", intercambio), ("opción omitida", incompleta)):
            with self.subTest(alteracion=alteracion):
                leida = preparacion.deserializar_json(preparacion.a_json(editada), cli)
                with self.assertRaisesRegex(ErrorIntegridad, "configuración efectiva"):
                    verificar_preparacion(leida, entrada, cli, config)

    def test_m1_fecha_del_hecho_comparable_y_discrepante_queda_pendiente(self):
        entrada, salida_cli = entregas(resultado("fecha", mencion("29/02/2000")))
        for fecha_hecho, estado in (("01/03/2000", "pendiente"), ("2000-02-29", "validado")):
            with self.subTest(fecha_hecho=fecha_hecho):
                datos = salida_cli.model_dump()
                m = datos["resultados"][0]["menciones"][0]
                m["fecha_hecho"] = {"expresion": fecha_hecho, "precision": "dia"}
                m["evidencias"][0]["aporta"].append("fecha_hecho")
                cli = clinico.desde_datos(datos, entrada)
                salida, _ = preparar(entrada, cli, {"version": 2, "dictionary_ref": "sintetico",
                                                   "fields": [campo("fecha", "date_dmy")]})
                self.assertEqual(salida.campos[0].estado_preparacion, estado)
                if estado == "pendiente":
                    self.assertIsNone(salida.campos[0].valor_preparado)
                    self.assertIn("fecha del hecho", salida.campos[0].incidencias[0].motivo)

    def test_m5_incidencia_sin_pertinencia_estructurada_impide_codificar_ausencia(self):
        entrada, cli = entregas(resultado("alfa", estado="no_encontrado", motivo="Búsqueda terminada."))
        datos = entrada.model_dump()
        datos["documentos"].append({"id": "D2", "nombre_archivo": "auxiliar.pdf",
                                   "estado_validacion": "rechazado", "paginas": []})
        incidencia = {"motivo": "Archivo auxiliar no procesable", "efecto": "No afecta a la variable solicitada",
                      "referencia": {"documento_id": "D2"}}
        datos.update(estado_global="procesado_con_incidencias", incidencias=[incidencia])
        entrada = documental.desde_datos(datos)
        datos = cli.model_dump()
        datos["resultados"][0]["cobertura"]["incidencias"] = [incidencia]
        cli = clinico.desde_datos(datos, entrada)
        salida, _ = preparar(entrada, cli, {"version": 2, "dictionary_ref": "sintetico", "fields": [
            campo("alfa", "dropdown", options={"555": "Sin registrar"}, absence_codes=[555],
                  absence={"code": 555, "rule_ref": "sintetico/ausencia"})]})
        self.assertEqual((salida.campos[0].estado_preparacion, salida.campos[0].valor_preparado), ("pendiente", None))

    def test_l1_un_entero_fuera_del_limite_json_no_bloquea_otro_campo(self):
        for digitos, esperado in ((4300, "validado"), (4301, "incompatible")):
            with self.subTest(digitos=digitos):
                salida = ejecutar([campo("numero", "number"), campo("otro", "number")],
                                  resultado("numero", mencion("9" * digitos)), resultado("otro", mencion(5)))
                self.assertEqual(salida.campos[0].estado_preparacion, esperado)
                leida = preparacion.deserializar_json(preparacion.a_json(salida), salida.clinica)
                self.assertEqual(leida.campos[1].valor_preparado, 5)

    def test_ca07_negacion_aplicable_prepara_cero_y_silencio_conserva_sin_dato(self):
        alfa = campo("alfa_presente", "yesno", "alfa", options={"1": "Sí", "0": "No"},
                     matches={"Alfa": 1}, negated_matches={"Alfa": 0}, temporal_scope="actual")
        for sujeto, ambito, codigo in (("paciente", "actual", 0), ("familiar", "actual", None),
                                       ("paciente", "histórico", None)):
            with self.subTest(sujeto=sujeto, ambito=ambito):
                salida = ejecutar([alfa], resultado(
                    "alfa", mencion("Alfa", polaridad="negada", sujeto=sujeto),
                    estado="negacion_documentada", ambito_temporal=ambito))
                preparado, = salida.campos
                self.assertEqual(preparado.valor_preparado, codigo)
                self.assertEqual(preparado.estado_preparacion, "validado" if codigo == 0 else "pendiente")
                if codigo == 0:
                    self.assertEqual(preparado.origenes[0].mencion_id, "M1")
                    self.assertEqual(salida.clinica.resultados[0].menciones[0].polaridad, "negada")
        silencio = resultado("alfa", estado="no_encontrado", motivo="Búsqueda sintética sin mención.")
        salida = ejecutar([alfa], silencio)
        preparado, = salida.campos
        self.assertEqual((preparado.estado_preparacion, preparado.valor_preparado), ("sin_dato", None))
        self.assertEqual(salida.clinica.resultados[0].estado, "no_encontrado")

    def test_ca28_campos_especiales_con_candidatos_no_se_asignan(self):
        campos = [campo("total_muestra", "calc", formula="[longitud]+1"),
                  campo("guia_muestra", "descriptive"),
                  campo("etiqueta_muestra", "text", annotation="@CALCTEXT([longitud])")]
        salida = ejecutar(campos, resultado("total_muestra", mencion(5)),
                          resultado("guia_muestra", mencion("Instrucciones")),
                          resultado("etiqueta_muestra", mencion("Etiqueta")))
        self.assertEqual([(c.estado_preparacion, c.valor_preparado) for c in salida.campos],
                         [("no_es_campo_de_entrada", None), ("no_es_campo_de_entrada", None),
                          ("pendiente", None)])
        self.assertIn("@CALCTEXT", salida.campos[2].incidencias[0].motivo)

    def test_ca29_codigo_de_ausencia_requiere_regla_del_campo_y_busqueda_completa(self):
        for codigo in (555, 87, 99):
            with self.subTest(codigo=codigo):
                opciones = {str(codigo): "Sin registrar"}
                regla = f"sintetico/ausencia/{codigo}"
                campos = [campo("clase_muestra", "dropdown", "clase", options=opciones),
                          campo("clasificacion", "dropdown", "clase", options=opciones, absence_codes=[codigo],
                                absence={"code": codigo, "rule_ref": regla})]
                salida = ejecutar(campos, resultado("clase", estado="no_encontrado",
                                                    motivo="Búsqueda sintética sin mención."))
                sin_regla, con_regla = salida.campos
                self.assertEqual((sin_regla.estado_preparacion, sin_regla.valor_preparado), ("sin_dato", None))
                self.assertEqual((con_regla.estado_preparacion, con_regla.valor_preparado), ("validado", codigo))
                self.assertEqual(con_regla.correspondencia_ref, regla)
                self.assertEqual((con_regla.origenes[0].resultado_id, con_regla.origenes[0].mencion_id),
                                 ("C_clase", None))
                self.assertEqual(salida.clinica.resultados[0].cobertura.documentos_evaluados, ["D1"])
                incompleto = ejecutar(campos, resultado(
                    "clase", estado="ambiguo_o_insuficiente", motivo="Búsqueda sintética interrumpida.",
                    cobertura={"documentos_evaluados": ["D1"], "desenlace_busqueda": "interrumpida"}))
                self.assertEqual([(c.estado_preparacion, c.valor_preparado) for c in incompleto.campos],
                                 [("pendiente", None), ("pendiente", None)])

    def test_ca24_dropdown_prepara_codigo_interno_y_conserva_origen(self):
        serie = campo("serie_ficticia", "dropdown", "serie_clinica",
                      options={"21": "01", "42": "02"}, matches={"01": 21, "02": 42})
        for etiqueta, esperado in (("01", 21), ("02", 42)):
            with self.subTest(etiqueta=etiqueta):
                salida = ejecutar([serie], resultado("serie_clinica", mencion(etiqueta)))
                preparado, = salida.campos
                self.assertEqual(preparado.valor_preparado, esperado)
                self.assertEqual(preparado.diccionario_ref, "diccionario-sintetico")
                self.assertEqual(preparado.correspondencia_ref, serie["rule_ref"])
                self.assertEqual(preparado.origenes[0].resultado_id, "C_serie_clinica")

    def test_ca25_yesno_y_radio_se_asocian_por_variable_y_admiten_cero(self):
        campos = [
            campo("material_presente", "yesno", "presencia", options={"1": "Sí", "0": "No"},
                  matches={"Sí": 1}),
            campo("tipo_material", "radio", "tipo", options={"0": "Estándar", "5": "Especial"},
                  matches={"Estándar": 0, "Especial": 5}),
        ]
        salida = ejecutar(campos, resultado("tipo", mencion("Estándar")),
                          resultado("presencia", mencion("Sí")))
        self.assertEqual([(c.campo_id, c.valor_preparado, c.origenes[0].resultado_id)
                          for c in salida.campos],
                         [("material_presente", 1, "C_presencia"), ("tipo_material", 0, "C_tipo")])

    def test_ca26_numero_sin_rango_y_con_limites_inclusivos(self):
        for valor, limites, estado in (
            (123, {}, "validado"), (0, {"minimum": 0, "maximum": 100}, "validado"),
            (100, {"minimum": 0, "maximum": 100}, "validado"),
            (101, {"maximum": 100}, "incompatible"), (-1, {"minimum": 0}, "incompatible"),
            ("alto", {}, "incompatible"),
        ):
            with self.subTest(valor=valor, limites=limites):
                longitud = campo("longitud_muestra", "number", unit="cm", **limites)
                preparado, = ejecutar([longitud], resultado("longitud_muestra", mencion(valor, unidad="cm"))).campos
                self.assertEqual(preparado.estado_preparacion, estado)
                self.assertEqual(preparado.valor_preparado, valor if estado == "validado" else None)

    def test_ca26_fecha_bisiesta_e_incompatible_con_campo_independiente(self):
        campos = [campo("fecha_registro", "date_dmy"), campo("longitud", "number")]
        for fecha, estado in (("29/02/2000", "validado"), ("31/02/2000", "incompatible"),
                              ("29/02/1900", "incompatible")):
            with self.subTest(fecha=fecha):
                salida = ejecutar(campos, resultado("fecha_registro", mencion(fecha)),
                                  resultado("longitud", mencion(123)))
                registro, longitud = salida.campos
                self.assertEqual((registro.estado_preparacion, registro.valor_preparado),
                                 (estado, fecha if estado == "validado" else None))
                self.assertIn("date_dmy", registro.validaciones_refs)
                if estado == "incompatible":
                    self.assertEqual(registro.incidencias[0].tipo, "validacion")
                self.assertEqual(longitud.valor_preparado, 123)

    def test_ca27_checkbox_traza_cada_opcion_y_exige_autorizacion_de_parcial(self):
        presencia = campo("material_presente", "yesno", "presencia",
                          options={"1": "Sí", "0": "No"}, matches={"Sí": 1})
        visibilidad = "[material_presente] = '1'"
        regla = {"rule_ref": "sintetico/incorporacion", "expression": visibilidad}
        for autorizacion, decision in ((None, "pendiente"), (regla, "pendiente"),
                                       ({**regla, "allow_partial": True}, "proponible")):
            with self.subTest(decision=decision, autorizacion=autorizacion):
                usos = campo("usos_material", "checkbox", "usos",
                             options={"2": "Registro", "6": "Revisión", "8": "Archivo"},
                             matches={"Registro": 2, "Revisión": 6}, visibility=visibilidad,
                             incorporation=autorizacion)
                salida = ejecutar([usos, presencia], resultado("presencia", mencion("Sí")),
                                  resultado("usos", mencion("Registro"), mencion("Revisión")))
                self.assertEqual(salida.version_esquema, "2.0")
                salida = preparacion.deserializar_json(preparacion.a_json(salida), salida.clinica)
                casillas, _ = salida.campos
                self.assertEqual(casillas.valor_preparado, [2, 6])
                self.assertEqual([(o.codigo, o.nombre, o.estado, [r.mencion_id for r in o.origenes])
                                  for o in casillas.opciones],
                                 [(2, "usos_material___2", "marcada", ["M1"]),
                                  (6, "usos_material___6", "marcada", ["M2"]),
                                  (8, "usos_material___8", "indeterminada", [])])
                self.assertEqual([o.correspondencia_ref for o in casillas.opciones],
                                 [usos["rule_ref"], usos["rule_ref"], None])
                resultado_usos = salida.clinica.resultados[1]
                por_mencion = {m.id: m.evidencias[0].referencia.elemento_id for m in resultado_usos.menciones}
                self.assertEqual([por_mencion[o.origenes[0].mencion_id] for o in casillas.opciones[:2]],
                                 ["B2", "B3"])
                vis = casillas.dependencias[0]
                self.assertEqual((vis.tipo, vis.estado, vis.expresion), ("visibilidad", "cumplida", visibilidad))
                self.assertEqual(vis.valores_usados["valor_actual"], "1")
                self.assertEqual(casillas.incorporacion.estado, decision)

    def test_checkbox_negada_con_evidencia_y_desconocida_producen_distinta_visibilidad(self):
        usos = campo("usos", "checkbox", options={"1": "Registro", "2": "Archivo"},
                     matches={"Registro": 1}, negated_matches={"Archivo": 2})
        dependencia = "[usos(2)] = '1' and [n] >= '2'"
        campo_dependiente = campo("dependiente", "number", visibility=dependencia)
        for evidencia, estado_opcion, estado_vis in (
            (mencion("Archivo", polaridad="negada"), "no_marcada", "incumplida"),
            (None, "indeterminada", "no_evaluable"),
        ):
            with self.subTest(estado_opcion=estado_opcion):
                menciones = [mencion("Registro")]
                if evidencia is not None:
                    menciones.append(evidencia)
                salida = ejecutar([usos, campo_dependiente], resultado("usos", *menciones),
                                  resultado("dependiente", mencion(5)))
                casillas, dependiente = salida.campos
                self.assertEqual(casillas.valor_preparado, [1])
                opcion = casillas.opciones[1]
                self.assertEqual(opcion.estado, estado_opcion)
                self.assertEqual([origen.mencion_id for origen in opcion.origenes], ["M2"] if evidencia else [])
                visibilidad, = dependiente.dependencias
                self.assertEqual(visibilidad.estado, estado_vis)
                self.assertEqual(visibilidad.valores_usados["partes"][1]["campo"], "n")
                self.assertIsNone(visibilidad.valores_usados["partes"][1]["valor_actual"])
                self.assertEqual(dependiente.incorporacion.estado, "pendiente")
                self.assertEqual(dependiente.valor_preparado, 5)

    def test_ca25_incorporacion_tiene_su_propia_regla_con_o_sin_visibilidad(self):
        origen = campo("origen", "dropdown", options={"21": "01", "42": "02"}, matches={"01": 21})
        casos = ((None, "proponible", "[origen] = '21'"),
                 ("[origen] = '42'", "proponible", "[origen] = '21'"),
                 ("[ausente] = '1'", "proponible", "[origen] = '21'"),
                 ("[origen] = '21'", "excluida", "[origen] = '42'"),
                 ("[origen] = '21'", "pendiente", "[origen] = '21' or [origen] = '42'"))
        for vis, estado, regla in casos:
            with self.subTest(vis=vis, estado=estado):
                destino = campo("destino", "number", visibility=vis,
                                incorporation={"rule_ref": "sintetico/inc", "expression": regla})
                salida = ejecutar([origen, destino], resultado("destino", mencion(15)),
                                  resultado("origen", mencion("01")))
                objetivo = salida.campos[1]
                self.assertEqual(objetivo.incorporacion.estado, estado)
                self.assertEqual(objetivo.incorporacion.regla_ref, "sintetico/inc")
                self.assertEqual(objetivo.dependencias[-1].expresion, regla)
                self.assertEqual(objetivo.valor_preparado, 15)

    def test_dependencias_descartan_resultados_invalidos_ambiguos_o_inexistentes(self):
        base = campo("base", "number", maximum=100)
        destino = campo("destino", "number", visibility="[base] >= '2'",
                        incorporation={"rule_ref": "sintetico/inc", "expression": "[base] >= '2'"})
        for resultados_base, estado_base in (
            ([resultado("base", mencion(125))], "incompatible"),
            ([resultado("base", mencion(5, rol="contextual"), estado="ambiguo_o_insuficiente",
                        motivo="La mención no aporta el dato con evidencia suficiente.")], "pendiente"),
            ([resultado("base", estado="no_encontrado", motivo="No hay dato.")], "sin_dato"),
            ([], "pendiente"),
        ):
            with self.subTest(estado_base=estado_base):
                salida = ejecutar([destino, base], *resultados_base, resultado("destino", mencion(10)))
                objetivo, fuente = salida.campos
                self.assertEqual((fuente.estado_preparacion, fuente.valor_preparado), (estado_base, None))
                self.assertEqual([d.estado for d in objetivo.dependencias], ["no_evaluable", "no_evaluable"])
                self.assertTrue(all(d.valores_usados["valor_actual"] is None for d in objetivo.dependencias))
                self.assertEqual((objetivo.valor_preparado, objetivo.incorporacion.estado), (10, "pendiente"))

    def test_visibilidad_malformada_queda_no_evaluable_aunque_no_tenga_corchetes(self):
        destino = campo("destino", "number", visibility="sintaxis no soportada")
        salida = ejecutar([destino], resultado("destino", mencion(10)))
        dependencia, = salida.campos[0].dependencias
        self.assertEqual(dependencia.estado, "no_evaluable")
        self.assertEqual(dependencia.expresion, destino["visibility"])

    def test_ca29_ausencia_con_seleccion_temporal_pendiente_no_se_codifica(self):
        definicion = campo("clase", "dropdown", options={"87": "Sin registrar"}, absence_codes=[87],
                           absence={"code": 87, "rule_ref": "sintetico/ausencia"})
        salida = ejecutar([definicion], resultado("clase", estado="no_encontrado", motivo="Sin mención.",
                                                  seleccion_temporal_pendiente=True))
        self.assertEqual((salida.campos[0].estado_preparacion, salida.campos[0].valor_preparado),
                         ("pendiente", None))

    def test_asociacion_ambigua_por_variable_no_elige_por_orden(self):
        definiciones = [campo("base", "number"), campo("independiente", "number")]
        salida = ejecutar(definiciones, resultado("base", mencion(1)), resultado("independiente", mencion(3)),
                          resultado("base", mencion(2), id="C_otra_base"))
        base, independiente = salida.campos
        self.assertEqual((base.estado_preparacion, base.valor_preparado), ("pendiente", None))
        self.assertEqual([o.resultado_id for o in base.origenes], ["C_base", "C_otra_base"])
        self.assertEqual(independiente.valor_preparado, 3)

    def test_incorporacion_distingue_regla_ausente_y_declaracion_no_aplica(self):
        explicita = {"rule_ref": "sintetico/sin-regla-adicional", "additional_rule": "no_aplica"}
        configuracion = [campo("pendiente", "number"), campo("permitido", "number", incorporation=explicita)]
        salida = ejecutar(configuracion, resultado("permitido", mencion(5)), resultado("pendiente", mencion(7)))
        salida = preparacion.deserializar_json(preparacion.a_json(salida), salida.clinica)
        pendiente, permitido = salida.campos
        self.assertEqual((pendiente.incorporacion.estado, pendiente.incorporacion.regla_adicional,
                          pendiente.incorporacion.regla_ref), ("pendiente", "ausente", None))
        self.assertEqual((permitido.incorporacion.estado, permitido.incorporacion.regla_adicional,
                          permitido.incorporacion.regla_ref),
                         ("proponible", "no_aplica", explicita["rule_ref"]))
        self.assertEqual(permitido.dependencias, [])

    def test_visibilidad_e_incorporacion_conservan_sus_propios_operandos(self):
        definiciones = [campo("origen_vis", "number"), campo("origen_inc", "number"),
                        campo("destino", "number", visibility="[origen_vis] >= '2'",
                              incorporation={"rule_ref": "sintetico/inc", "expression": "[origen_inc] >= '2'"})]
        salida = ejecutar(definiciones, resultado("destino", mencion(8)), resultado("origen_inc", mencion(3)),
                          resultado("origen_vis", mencion(1)))
        salida = preparacion.deserializar_json(preparacion.a_json(salida), salida.clinica)
        campo_destino = salida.campos[2]
        visibilidad, incorporacion = campo_destino.dependencias
        self.assertEqual((visibilidad.valores_usados["campo"], visibilidad.valores_usados["valor_actual"],
                          visibilidad.aplicabilidad), ("origen_vis", 1, "no_aplica"))
        self.assertEqual((incorporacion.valores_usados["campo"], incorporacion.valores_usados["valor_actual"],
                          incorporacion.aplicabilidad), ("origen_inc", 3, None))
        self.assertEqual(campo_destino.incorporacion.estado, "proponible")

    def test_contradiccion_y_seleccion_temporal_no_alimentan_dependencias(self):
        definiciones = [campo("base", "number"),
                        campo("destino", "number", visibility="[base] >= '2'",
                              incorporation={"rule_ref": "sintetico/inc", "expression": "[base] >= '2'"})]
        for resultado_base in (
            resultado("base", mencion(5), mencion(8, polaridad="negada"), estado="contradictorio"),
            resultado("base", mencion(5), mencion(8), seleccion_temporal_pendiente=True),
        ):
            with self.subTest(estado=resultado_base["estado"]):
                salida = ejecutar(definiciones, resultado("destino", mencion(9)), resultado_base)
                base, destino = salida.campos
                self.assertEqual((base.estado_preparacion, base.valor_preparado), ("pendiente", None))
                self.assertEqual([(d.estado, d.valores_usados["campo"], d.valores_usados["valor_actual"])
                                  for d in destino.dependencias],
                                 [("no_evaluable", "base", None), ("no_evaluable", "base", None)])
                self.assertEqual((destino.valor_preparado, destino.incorporacion.estado), (9, "pendiente"))
