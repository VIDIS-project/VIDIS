"""Recorrido experimental de efectos adversos con transporte Ollama doble."""

import unittest

from src.cu04.contracts.clinico import Evidencia, Mencion
from src.cu04.contracts.documental import ReferenciaDocumental
from src.cu04.motor_extraccion import Definicion, PropuestaVariable
from src.cu04.validacion_efectos_qt import comprobar_episodios
from tests.fixtures.lote_106.casos import (
    CYCLE, DELAY, DELAY_DETAIL, DIARRHEA, GRADES, INCREASE, INCREASE_AMOUNT, INCREASE_CYCLE, LINE, POSITIVE,
    REDUCTION, REDUCTION_AMOUNT, REDUCTION_CYCLE,
)
from tests.test_cu04_lote_102 import FOLLOWUP, SCHEME, TOTAL, TREATMENT, PerfilLotesWeb


def finding(field, quote, value, **attributes):
    return {"field": field, "quote": quote, "value": value, **attributes}


def mentions(field):
    return field["clinicalResults"][0]["mentions"]


class EfectosAdversosTest(PerfilLotesWeb):
    conjunto = True
    destination_field = REDUCTION_AMOUNT

    async def comprobar_contextual(self, field, source, value, **attributes):
        url, _ = await self.ejecutar([field], [finding(field, source, value, **attributes)])
        entry = (await self.resultado(url))[field]
        self.assertEqual((await self.client.delete(url)).status_code, 204)
        self.assertEqual(entry["clinicalState"], "ambiguo_o_insuficiente")
        self.assertIsNone(entry["value"])
        mention, = mentions(entry)
        self.assertEqual(mention["role"], "contextual")
        self.assertIsNone(mention["value"])
        self.assertIsNone(mention["temporality"])
        evidence, = mention["evidence"]
        self.assertEqual(evidence["fragmento"], attributes.get("returned_quote", source))
        self.assertEqual(evidence["documento_id"], "D1")
        self.assertEqual(evidence["pagina"], 1)
        self.assertTrue(evidence["bloque_id"])

    async def test_f03_reproducciones_originales(self):
        for clause in ("comprobar si se redujo", "en el control de su cónyuge se redujo"):
            with self.subTest(clause=clause):
                await self.comprobar_contextual(
                    REDUCTION_AMOUNT, f"Tercera línea, ciclo 14: {clause} la dosis en 18 mg.", "18 mg",
                )

    async def test_f03_polaridad_y_atribucion_de_ajustes(self):
        for field, verb in ((REDUCTION, "redujo"), (INCREASE, "aumentó"), (DELAY, "retrasó")):
            for negation, value, polarity in (("", "Sí", "afirmada"), ("no ", "no", "negada")):
                clause = f"{negation}se {verb} la dosis"
                quote = f"Tercera línea, ciclo 14: {clause}"
                with self.subTest(field=field, polarity=polarity):
                    await self.comprobar_contextual(
                        field, quote + " según el control de su cónyuge.", value,
                        returned_quote=quote, polarity=polarity,
                    )
                    await self.comprobar_contextual(
                        field, f"Tercera línea, ciclo 14: comprobar si {clause}.", value, polarity=polarity,
                    )
                    url, _ = await self.ejecutar([field], [finding(field, quote + ".", value, polarity=polarity)])
                    expected = "respaldado" if polarity == "afirmada" else "negacion_documentada"
                    self.assertEqual((await self.resultado(url))[field]["clinicalState"], expected)
                    self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_f04_reproduccion_original(self):
        await self.comprobar_contextual(
            DIARRHEA, "Tercera línea, ciclo 15: se descartó diarrea CTCAE grado 2.", "2",
        )

    async def test_f04_alcance_de_negacion_para_los_diez_efectos(self):
        for index, (field, effect) in enumerate(GRADES.items()):
            grade = str(index % 5 + 1)
            quote = f"Tercera línea, ciclo 15: {effect} CTCAE grado {grade}"
            with self.subTest(field=field):
                await self.comprobar_contextual(
                    field, f"Se descartó el siguiente efecto: {quote}.", grade, returned_quote=quote,
                )
                url, _ = await self.ejecutar([field], [finding(field, quote + ".", grade)])
                entry = (await self.resultado(url))[field]
                self.assertEqual(entry["clinicalState"], "respaldado")
                self.assertEqual(mentions(entry)[0]["value"]["value"], grade)
                self.assertIsNone(entry["value"])
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_f05_reproducciones_originales(self):
        await self.comprobar_contextual(
            REDUCTION_AMOUNT, "Tercera línea, ciclo 17: se redujo la dosis en 18 mg por kg.", "18 mg",
        )
        quote = "Tercera línea, ciclo 17: se retrasó la dosis siete días"
        await self.comprobar_contextual(DELAY_DETAIL, quote + " o diez días.", "siete días", returned_quote=quote)

    async def test_f05_unidades_compuestas_y_duracion_completa(self):
        for field, verb in ((REDUCTION_AMOUNT, "redujo"), (INCREASE_AMOUNT, "aumentó")):
            prefix = f"Tercera línea, ciclo 17: se {verb} la dosis en 18 mg"
            for unit in ("/kg", "/m²", "/m2", " por kg"):
                with self.subTest(field=field, unit=unit):
                    await self.comprobar_contextual(field, prefix + unit + ".", "18 mg", returned_quote=prefix)
                    if unit.startswith("/"):
                        value = "18 mg" + unit
                        url, _ = await self.ejecutar([field], [finding(field, prefix + unit + ".", value)])
                        self.assertEqual((await self.resultado(url))[field]["value"], value)
                        self.assertEqual((await self.client.delete(url)).status_code, 204)
        quote = "Tercera línea, ciclo 17: se retrasó la dosis siete días"
        for continuation in (" a diez días", " y medio", " / 10 días", " o 10 días", "; o diez días"):
            with self.subTest(continuation=continuation):
                await self.comprobar_contextual(
                    DELAY_DETAIL, quote + continuation + ".", "siete días", returned_quote=quote,
                )

    async def test_f05_alternativa_dudosa_impide_escalar_y_aisla_otra_variable(self):
        quote = "Tercera línea, ciclo 17: se retrasó la dosis siete días"
        url, _ = await self.ejecutar([DELAY_DETAIL, DIARRHEA], [
            finding(DELAY_DETAIL, *POSITIVE[DELAY_DETAIL]),
            finding(DELAY_DETAIL, quote + " o diez días.", "siete días", returned_quote=quote),
            finding(DIARRHEA, *POSITIVE[DIARRHEA]),
        ])
        result = await self.resultado(url)
        delay = result[DELAY_DETAIL]
        clinical, = delay["clinicalResults"]
        self.assertIsNone(delay["value"])
        self.assertTrue(clinical["temporalSelectionPending"])
        self.assertEqual(clinical["relations"], [])
        self.assertEqual([m["role"] for m in clinical["mentions"]], ["candidato", "contextual"])
        self.assertEqual(result[DIARRHEA]["clinicalState"], "respaldado")
        self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_veinte_campos_y_citas_por_tipo(self):
        url, _ = await self.ejecutar(list(POSITIVE), [
            finding(field, quote, value) for field, (quote, value) in POSITIVE.items()
        ])
        result = await self.resultado(url)
        self.assertEqual(set(result), set(POSITIVE))
        for field, (quote, value) in POSITIVE.items():
            with self.subTest(field=field):
                entry = result[field]
                self.assertEqual(entry["clinicalState"], "respaldado")
                self.assertEqual(entry["preparationState"], "pendiente")
                mention, = mentions(entry)
                self.assertEqual(mention["value"]["value"], str(value))
                self.assertEqual(mention["evidence"][0]["fragmento"], quote)
                self.assertEqual(mention["evidence"][0]["pagina"], 1)
                if entry["editor"]["kind"] != "text":
                    self.assertIsNone(entry["value"])

    async def test_alternativas_incluso_cuando_coincide_el_valor(self):
        for other_grade in ("1", "2"):
            with self.subTest(other_grade=other_grade):
                quotes = ["Segunda línea, ciclo 3: diarrea CTCAE grado 2.",
                          f"Segunda línea, ciclo 4: diarrea CTCAE grado {other_grade}."]
                url, _ = await self.ejecutar([DIARRHEA, CYCLE], [
                    finding(DIARRHEA, quote, grade) for quote, grade in zip(quotes, ("2", other_grade))
                ] + [finding(CYCLE, quote, cycle) for cycle, quote in enumerate(quotes, 3)])
                result = await self.resultado(url)
                for field in (DIARRHEA, CYCLE):
                    clinical, = result[field]["clinicalResults"]
                    self.assertTrue(clinical["temporalSelectionPending"])
                    self.assertEqual(len({m["mentionId"] for m in clinical["mentions"]}), 2)
                    self.assertEqual([m["evidence"][0]["fragmento"] for m in clinical["mentions"]], quotes)
                    self.assertEqual([m["temporality"] for m in clinical["mentions"]],
                                     ["Segunda línea, ciclo 3", "Segunda línea, ciclo 4"])
                corrected = await self.revisar(url, DIARRHEA, 0, "correct", {"kind": "code", "value": "2"})
                self.assertEqual(corrected["review"]["reviewedSet"]["assignments"], [])
                self.assertEqual(await self.resultado(url), result)
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_citas_literales_no_acreditan_atribuciones_incorrectas(self):
        cases = (
            (DIARRHEA, "Segunda línea, ciclo 3: náuseas CTCAE grado 2.", "2", {}),
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea CTCAE grado 1.", "2", {}),
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea CTCAE grado 2.", "2",
             {"temporality": "ciclo 4"}),
            (DIARRHEA, "Segunda línea, ciclo 3: no presenta diarrea CTCAE grado 2.", "2", {}),
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea sin graduar y náuseas CTCAE grado 2.", "2", {}),
            (REDUCTION_AMOUNT, "Segunda línea, ciclo 4: se planificó reducir la dosis un 20 %.", "20 %", {}),
            (REDUCTION_AMOUNT, "Segunda línea, ciclo 4: dosis anterior 100 mg, dosis actual 80 mg.", "20 %", {}),
            (REDUCTION_AMOUNT, "Segunda línea, ciclo 4: se aumentó la dosis un 20 %.", "20 %", {}),
            (REDUCTION_AMOUNT, "Segunda línea, ciclo 4: se redujo la dosis a 80 mg.", "80 mg", {}),
            (INCREASE_AMOUNT, "Segunda línea, ciclo 4: se aumentó la dosis a 80 mg.", "80 mg", {}),
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea CTCAE grado 2 - 3.", "2", {}),
            (CYCLE, "Segunda línea: recibió 3 ciclos de tratamiento.", 3, {}),
            (LINE, "Ciclo 3: se administró esquema Alfa.", "Segunda línea", {}),
        )
        for field, quote, value, attrs in cases:
            with self.subTest(quote=quote, attributes=attrs):
                url, _ = await self.ejecutar([field], [finding(field, quote, value, **attrs)])
                entry = (await self.resultado(url))[field]
                self.assertEqual(entry["clinicalState"], "ambiguo_o_insuficiente")
                self.assertIsNone(entry["value"])
                mention, = mentions(entry)
                self.assertEqual(mention["role"], "contextual")
                self.assertEqual(mention["evidence"][0]["fragmento"], quote)
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_abstencion_ante_valores_numericos_compuestos(self):
        cases = (
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea CTCAE grado 2 o 3.", "2", " o 3"),
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea CTCAE grado 2/3.", "2", "/3"),
            (DIARRHEA, "Segunda línea, ciclo 3: diarrea CTCAE grado 2 o diarrea CTCAE grado 3.", "3", None),
            (CYCLE, "Segunda línea, ciclo 3 o ciclo 4: se administró la dosis.", 4, None),
            (CYCLE, "Segunda línea, ciclo 3 o 4: se administró la dosis.", 3, None),
            (CYCLE, "Segunda línea, ciclo 3 a 4: se administró la dosis.", 3, None),
            (CYCLE, "Segunda línea, ciclo 3,5: se administró la dosis.", 3, None),
            (REDUCTION_AMOUNT, "Segunda línea, ciclo 3: se redujo la dosis un 20 % o 30 %.", "20 %", " o 30 %"),
            (REDUCTION_AMOUNT, "Segunda línea, ciclo 3: se redujo la dosis un 20 %-30 %.", "20 %", "-30 %"),
            (INCREASE_AMOUNT, "Segunda línea, ciclo 3: se aumentó la dosis en 50 mg / kg.", "50 mg", " / kg"),
        )
        for field, source, value, suffix in cases:
            quotes = (source, source.split(suffix)[0]) if suffix else (source,)
            for quote in quotes:
                with self.subTest(field=field, source=source, quote=quote):
                    url, _ = await self.ejecutar([field], [finding(field, source, value, returned_quote=quote)])
                    entry = (await self.resultado(url))[field]
                    self.assertEqual((await self.client.delete(url)).status_code, 204)
                    self.assertEqual(entry["clinicalState"], "ambiguo_o_insuficiente")
                    self.assertIsNone(entry["value"])
                    mention, = mentions(entry)
                    self.assertEqual(mention["role"], "contextual")
                    self.assertIsNone(mention["value"])
                    self.assertEqual(mention["evidence"][0]["fragmento"], quote)

    async def test_no_atribuye_grados_negaciones_ni_cantidades_de_otros_hechos(self):
        cases = (
            (DIARRHEA, "diarrea leve y neutropenia CTCAE grado 2", "2", "afirmada"),
            (DIARRHEA, "diarrea en remisión y dermatitis CTCAE grado 3", "3", "afirmada"),
            (REDUCTION, "se redujo la dosis, no hubo fiebre", "no", "negada"),
            (INCREASE, "se aumentó la dosis y no hubo reacción cutánea", "no", "negada"),
            (REDUCTION_AMOUNT, "se redujo la dosis por pérdida de peso de un 20 %", "20 %", "afirmada"),
            (INCREASE_AMOUNT, "se aumentó la dosis después de una respuesta del 50 %", "50 %", "afirmada"),
            (REDUCTION_AMOUNT, "se redujo la dosis a un 80 %", "80 %", "afirmada"),
            (DELAY_DETAIL, "se retrasó la dosis por fiebre de siete días", "siete días", "afirmada"),
        )
        for field, text, value, polarity in cases:
            with self.subTest(field=field, text=text):
                quote = f"Segunda línea, ciclo 3: {text}."
                url, _ = await self.ejecutar([field], [finding(field, quote, value, polarity=polarity)])
                entry = (await self.resultado(url))[field]
                self.assertEqual((await self.client.delete(url)).status_code, 204)
                self.assertEqual(entry["clinicalState"], "ambiguo_o_insuficiente")
                self.assertIsNone(entry["value"])
                mention, = mentions(entry)
                self.assertEqual(mention["role"], "contextual")
                self.assertIsNone(mention["value"])
                self.assertEqual(mention["evidence"][0]["fragmento"], quote)

    async def test_no_equipara_ajustes_iguales_con_distinta_evidencia(self):
        cases = (
            ("03/05/2024: Segunda línea, ciclo 3: se redujo la dosis un 20 %.",
             "10/05/2024: Segunda línea, ciclo 3: se redujo la dosis un 20 %."),
            ("Segunda línea, ciclo 3: se redujo la dosis un 20 % de Alfa.",
             "Segunda línea, ciclo 3: se redujo la dosis un 20 % de Beta."),
            ("Segunda línea, ciclo 3: se redujo la dosis un 20 %.",
             "Segunda línea, ciclo 3: reducción de dosis del 20 % documentada."),
        )
        for quotes in cases:
            with self.subTest(quotes=quotes):
                url, _ = await self.ejecutar(
                    [REDUCTION_AMOUNT], [finding(REDUCTION_AMOUNT, q, "20 %") for q in quotes],
                    relations={REDUCTION_AMOUNT: [
                        {"primera_id": "M1", "segunda_id": "M2", "tipo": "mismo_hecho"},
                    ]},
                )
                entry = (await self.resultado(url))[REDUCTION_AMOUNT]
                self.assertEqual((await self.client.delete(url)).status_code, 204)
                result, = entry["clinicalResults"]
                self.assertEqual(entry["clinicalState"], "respaldado")
                self.assertIsNone(entry["value"])
                self.assertTrue(result["temporalSelectionPending"])
                self.assertNotEqual(result["relations"][0]["kind"], "mismo_hecho")
                self.assertEqual([m["value"]["value"] for m in result["mentions"]], ["20 %", "20 %"])
                self.assertEqual([m["evidence"][0]["fragmento"] for m in result["mentions"]], list(quotes))

    async def test_conserva_mismo_hecho_si_ambas_propuestas_citan_la_misma_ocurrencia(self):
        quote, value = POSITIVE[REDUCTION_AMOUNT]
        url, _ = await self.ejecutar(
            [REDUCTION_AMOUNT], [finding(REDUCTION_AMOUNT, quote, value)] * 2,
            relations={REDUCTION_AMOUNT: [
                {"primera_id": "M1", "segunda_id": "M2", "tipo": "mismo_hecho"},
            ]},
        )
        entry = (await self.resultado(url))[REDUCTION_AMOUNT]
        result, = entry["clinicalResults"]
        self.assertEqual(entry["value"], "20 %")
        self.assertFalse(result["temporalSelectionPending"])
        self.assertEqual(result["relations"][0]["kind"], "mismo_hecho")

    async def test_cita_compartida_con_dos_ajustes_no_acredita_mismo_hecho(self):
        quote = "Línea 2, ciclo 3: el 3/5 se redujo la dosis un 20 %, el 9/5 se redujo la dosis un 20 %."
        url, _ = await self.ejecutar(
            [REDUCTION_AMOUNT], [finding(REDUCTION_AMOUNT, quote, "20 %")] * 2,
            relations={REDUCTION_AMOUNT: [
                {"primera_id": "M1", "segunda_id": "M2", "tipo": "mismo_hecho"},
            ]},
        )
        entry = (await self.resultado(url))[REDUCTION_AMOUNT]
        result, = entry["clinicalResults"]
        self.assertIsNone(entry["value"])
        self.assertTrue(result["temporalSelectionPending"])
        self.assertEqual(result["relations"][0]["kind"], "incierta")
        self.assertEqual([m["evidence"][0]["fragmento"] for m in result["mentions"]], [quote, quote])

    async def test_caso_de_la_issue_con_reduccion_del_ciclo_tres(self):
        grade3 = "Segunda línea, ciclo 3: diarrea CTCAE grado 2;"
        reduction = "reducción de dosis del 20 % documentada en ciclo 3."
        grade4 = "Ciclo 4: diarrea CTCAE grado 1."
        findings = [
            finding(DIARRHEA, grade3, "2"),
            finding(REDUCTION_AMOUNT, reduction, "20 %"),
            finding(DIARRHEA, grade4, "1"),
        ]
        url, _ = await self.ejecutar([DIARRHEA, REDUCTION_AMOUNT], findings)
        result = await self.resultado(url)
        clinical, = result[DIARRHEA]["clinicalResults"]
        self.assertTrue(clinical["temporalSelectionPending"])
        self.assertEqual([m["value"]["value"] for m in clinical["mentions"]], ["2", "1"])
        self.assertEqual(clinical["mentions"][1]["temporality"], "ciclo 4")
        self.assertIsNone(result[DIARRHEA]["value"])
        self.assertEqual(result[REDUCTION_AMOUNT]["value"], "20 %")
        self.assertEqual(mentions(result[REDUCTION_AMOUNT])[0]["temporality"], "ciclo 3")

    async def test_dependencias_pendientes_con_padres_seleccionados_y_corregidos(self):
        pairs = (
            (REDUCTION, (REDUCTION_CYCLE, REDUCTION_AMOUNT), "[reducci_n_dosis] = '1'"),
            (INCREASE, (INCREASE_CYCLE, INCREASE_AMOUNT), "[aumento_dosis] = '1'"),
            (DELAY, (DELAY_DETAIL,), "[retraso_en_la_dosis] = '1'"),
        )
        for parent, details, expression in pairs:
            for selection in (details, (parent, *details)):
                with self.subTest(selection=selection):
                    items = [finding(field, *POSITIVE[field]) for field in details]
                    items.append(finding(parent, POSITIVE[parent][0].replace("ciclo 3", "ciclo 4"), "Sí"))
                    url, _ = await self.ejecutar(list(selection), items)
                    auto = await self.resultado(url)
                    self.assertEqual(set(auto), set(selection))
                    self.assertEqual(auto[details[-1]]["value"], POSITIVE[details[-1]][1])
                    before = (await self.client.get(url + "/review")).json()
                    snapshots = [before]
                    if parent in selection:
                        corrected = await self.revisar(url, parent, 0, "correct", {"kind": "code", "value": "0"})
                        snapshots.append(corrected["review"])
                    for snapshot in snapshots:
                        for field in snapshot["fields"]:
                            if field["fieldId"] in details:
                                condition = field["visibility"]["condition"]
                                self.assertEqual(condition["expression"], expression)
                                self.assertEqual(condition["state"], "no_evaluable")
                                self.assertIsNone(condition["operands"][0]["value"])
                    self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_negacion_ausencia_y_contradiccion(self):
        quote = "Segunda línea, ciclo 3: no se redujo la dosis."
        url, _ = await self.ejecutar([REDUCTION, DELAY], [
            finding(REDUCTION, quote, "no", polarity="negada"),
        ])
        result = await self.resultado(url)
        self.assertEqual(result[REDUCTION]["clinicalState"], "negacion_documentada")
        self.assertEqual(mentions(result[REDUCTION])[0]["value"]["value"], "no")
        self.assertEqual(result[DELAY]["clinicalState"], "no_encontrado")
        self.assertEqual((await self.client.delete(url)).status_code, 204)
        quotes = [f"Segunda línea, ciclo 3: diarrea CTCAE grado {grade}." for grade in (2, 1)]
        url, _ = await self.ejecutar(
            [DIARRHEA], [finding(DIARRHEA, quote, grade) for quote, grade in zip(quotes, ("2", "1"))],
            relations={DIARRHEA: [{"primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion"}]},
        )
        entry = (await self.resultado(url))[DIARRHEA]
        self.assertEqual(entry["clinicalState"], "contradictorio")
        self.assertEqual([m["evidence"][0]["fragmento"] for m in mentions(entry)], quotes)

    async def test_cobertura_y_formatos_invalidos_aislan_campos(self):
        grade_quote, _ = POSITIVE[DIARRHEA]
        for invalid in ("0", "6", "2–3", "555"):
            with self.subTest(invalid=invalid):
                url, status = await self.ejecutar([DIARRHEA, REDUCTION_AMOUNT, CYCLE, LINE], [
                    finding(DIARRHEA, grade_quote, invalid),
                    finding(REDUCTION_AMOUNT, *POSITIVE[REDUCTION_AMOUNT]),
                    finding(CYCLE, *POSITIVE[CYCLE]),
                    finding(LINE, *POSITIVE[LINE], returned_quote="Cita ajena al PDF."),
                ], partial_for=(REDUCTION_AMOUNT,))
                self.assertEqual(status["state"], "completada_con_incidencias")
                payload = (await self.client.get(url + "/result")).json()
                self.assertTrue({"formato_mencion_categorica", "cita_no_literal"} <=
                                {issue["code"] for issue in payload["issues"]})
                results = {field["id"]: field for field in payload["fields"]}
                self.assertEqual(results[CYCLE]["clinicalState"], "respaldado")
                self.assertEqual(results[REDUCTION_AMOUNT]["clinicalState"], "ambiguo_o_insuficiente")
                self.assertIsNone(results[REDUCTION_AMOUNT]["value"])
                self.assertEqual(len(mentions(results[REDUCTION_AMOUNT])), 1)
                self.assertFalse(mentions(results[DIARRHEA]))
                self.assertFalse(mentions(results[LINE]))
                await self.revisar(url, DIARRHEA, 0, "correct", {"kind": "code", "value": "555"}, expected_code=422)
                self.assertEqual((await self.client.delete(url)).status_code, 204)

    async def test_coexistencia_de_piloto_y_los_cinco_lotes(self):
        cases = [
            finding(TREATMENT, "Recibió quimioterapia.", "Quimioterapia"),
            finding(TOTAL, "Total de líneas recibidas: 2.", 2),
            finding(SCHEME, "Primera línea administrada: esquema Alfa.", "esquema Alfa"),
            finding("linea_qt_2", "Segunda línea administrada: esquema Beta.", "esquema Beta"),
            finding(FOLLOWUP, "Último seguimiento de la primera línea 12/05/2024.", "12/05/2024"),
            finding("quimioterapia_completada", "Finalizó quimioterapia sin completar el curso.", "curso completado", polarity="negada"),
            finding("fenotipo_dpyd", "Fenotipo DPYD: metabolizador intermedio.", "metabolizador intermedio"),
            finding(DIARRHEA, *POSITIVE[DIARRHEA]),
        ]
        catalog = (await self.client.get("/api/presentation")).json()
        self.assertEqual(catalog["uploadFieldIds"].count(TOTAL), 1)
        self.assertTrue(POSITIVE.keys() <= set(catalog["uploadFieldIds"]))
        selection = [item["field"] for item in cases]
        url, _ = await self.ejecutar(selection, cases)
        results = await self.resultado(url)
        self.assertEqual(set(results), set(selection))
        self.assertEqual(results[SCHEME]["value"], "esquema Alfa")
        self.assertEqual(results["linea_qt_2"]["value"], "esquema Beta")
        self.assertEqual(results["fenotipo_dpyd"]["value"], "metabolizador intermedio")
        self.assertEqual(results[FOLLOWUP]["value"], "12/05/2024")
        self.assertEqual(results["quimioterapia_completada"]["value"], 0)
        self.assertEqual(mentions(results[DIARRHEA])[0]["value"]["value"], "2")
        reviewed = await self.revisar(url, "fenotipo_dpyd", 0, "accept")
        self.assertEqual(reviewed["review"]["reviewedSet"]["assignments"], [])

    async def test_vacio_correccion_y_bloqueo_en_servidor(self):
        url, _ = await self.ejecutar([DIARRHEA, REDUCTION_AMOUNT], [
            finding(field, *POSITIVE[field]) for field in (DIARRHEA, REDUCTION_AMOUNT)
        ])
        empty = await self.revisar(url, DIARRHEA, 0, "accept")
        self.assertEqual(empty["review"]["decisions"][0]["kind"], "leave_empty")
        accepted = await self.revisar(url, REDUCTION_AMOUNT, 1, "accept")
        decision = next(d for d in accepted["review"]["decisions"] if d["fieldId"] == REDUCTION_AMOUNT)
        self.assertEqual(decision["value"]["value"], "20 %")
        corrected = await self.revisar(url, REDUCTION_AMOUNT, 2, "correct", {"kind": "text", "value": "21 %"})
        self.assertEqual(corrected["review"]["reviewedSet"]["assignments"], [])
        self.assertEqual((await self.resultado(url))[REDUCTION_AMOUNT]["value"], "20 %")
        await self.comprobar_bloqueo(url, 3)


class CotejoEvidenciasTest(unittest.TestCase):
    cita = "Ciclo 14: se redujo la dosis en 18 mg"

    def comprobar(self, textos, citas, partes):
        referencias = [ReferenciaDocumental(documento_id="D1", pagina=1, elemento_id=f"B{i}")
                       for i in range(len(textos))]
        evidencias = [Evidencia(referencia=ref, fragmento=cita, aporta=[parte])
                      for ref, cita, parte in zip(referencias, citas, partes, strict=True)]
        mencion = Mencion(
            id="M1", rol="candidato", polaridad="afirmada", sujeto="paciente", valor="18 mg",
            evidencias=evidencias,
        )
        propuesta = PropuestaVariable(
            variable_id=REDUCTION_AMOUNT, desenlace_busqueda="terminada",
            bloques_evaluados=referencias, menciones=[mencion],
        )
        variable = Definicion(REDUCTION_AMOUNT, "cu04/106/v1/427/definicion", {})
        bloques = {("D1", 1, ref.elemento_id): texto for ref, texto in zip(referencias, textos, strict=True)}
        resultado, = comprobar_episodios(variable, propuesta, bloques).menciones
        self.assertEqual(resultado.evidencias, evidencias)
        return resultado

    def test_cita_repetida_con_aparicion_incompatible(self):
        source = f"{self.cita}. Comprobar si es cierto: {self.cita}."
        result = self.comprobar([source], [self.cita], ["mencion"])
        self.assertEqual(result.rol, "contextual")
        self.assertIsNone(result.valor)

    def test_evidencia_compatible_no_oculta_otra_incompatible(self):
        for part in ("mencion", "contexto"):
            with self.subTest(aporta=part):
                conflict = "Ciclo 14: no se redujo la dosis."
                result = self.comprobar([self.cita, conflict], [self.cita, conflict], ["mencion", part])
                self.assertEqual(result.rol, "contextual")
                self.assertIsNone(result.valor)
                self.assertIsNone(result.temporalidad)

    def test_evidencia_auxiliar_sin_hecho_no_invalida_la_cita(self):
        date = "Fecha del informe: 10/05/2024."
        result = self.comprobar([self.cita, date], [self.cita, date], ["mencion", "contexto"])
        self.assertEqual(result.rol, "candidato")
        self.assertEqual(result.valor, "18 mg")
