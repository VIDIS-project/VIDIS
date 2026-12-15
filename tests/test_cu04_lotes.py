import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.cu04.config import ConfigError, diccionario_rcp, load_config


def lote(field_id="codigo_muestra", *, kind="text", **rules):
    return {
        "version": 2, "dictionary_ref": f"ensayo/{field_id}",
        "fields": [{
            "id": field_id, "kind": kind, "variable_id": f"clin_{field_id}",
            "rule_ref": f"ensayo/{field_id}/literal", **({"max_length": 40} if kind == "text" else {}), **rules,
        }],
        "clinical": [{
            "id": f"clin_{field_id}", "reference": f"ensayo/{field_id}/definicion",
            "label": field_id.replace("_", " "), "form": "Muestras ficticias",
            "subject": "paciente", "clinical_scope": f"Recuperar {field_id} solo si es explícito.",
            "sources": "PDF de ensayo", "evidence": "Cita literal que vincule el valor y la muestra.",
        }],
    }


class LotesTest(unittest.TestCase):
    def test_composicion_valida_y_huella(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "b.json").write_text(json.dumps(lote("cantidad", kind="number")))
            (root / "a.json").write_text(json.dumps(lote()))
            propios = [diccionario_rcp(load_config(root / nombre)).fields[0] for nombre in ("a.json", "b.json")]
            config = load_config(root)
            dictionary = diccionario_rcp(config)
            self.assertEqual(dictionary.fields, propios)
            self.assertEqual([field.id for field in dictionary.fields], ["codigo_muestra", "cantidad"])
            self.assertEqual(dictionary.dictionary_ref, load_config(root)["dictionary_ref"])
            changed = lote()
            changed["clinical"][0]["clinical_scope"] = "Una definición distinta."
            (root / "a.json").write_text(json.dumps(changed))
            self.assertNotEqual(dictionary.dictionary_ref, load_config(root)["dictionary_ref"])

    def test_rechaza_ids_duplicados_y_definiciones_incompletas(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = lote()
            (root / "a.json").write_text(json.dumps(config))
            (root / "b.json").write_text(json.dumps(config))
            with self.assertRaises(ConfigError):
                load_config(root)
            (root / "b.json").unlink()
            del config["clinical"][0]["evidence"]
            (root / "a.json").write_text(json.dumps(config))
            with self.assertRaises(ConfigError):
                load_config(root)

    def test_texto_sin_limite_exige_declarar_revision_sin_destino(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "lote.json"
            config = lote()
            del config["fields"][0]["max_length"]
            path.write_text(json.dumps(config))
            with self.assertRaises(ConfigError):
                load_config(path)
            config["fields"][0]["review_only"] = True
            path.write_text(json.dumps(config))
            self.assertTrue(diccionario_rcp(load_config(path)).fields[0].review_only)


class RecorridoLoteTest(unittest.TestCase):
    def test_solo_extrae_la_definicion_solicitada_con_su_alcance(self):
        from src.cu04.orquestacion import ejecutar
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta

        def proponer(entrada):
            variable, = entrada.variables
            self.assertEqual(variable.id, "clin_codigo_muestra")
            self.assertIn("explícito", variable.criterios["clinical_scope"])
            refs = [b.id for b in entrada.entrada.documentos[0].paginas[0].elementos]
            bloque = entrada.entrada.documentos[0].paginas[0].elementos[0]
            yield _propuesta(variable.id, refs, [_candidato("M1", "A-007", bloque.id, "A-007")])

        import fitz
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.json").write_text(json.dumps(lote()))
            (root / "b.json").write_text(json.dumps(lote("cantidad", kind="number")))
            pdf = root / "muestra.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((50, 50), "Codigo de muestra: A-007")
                doc.save(pdf)
            salida = ejecutar([pdf], root, True, motor=MotorControlado(proponer),
                              field_ids=frozenset({"codigo_muestra"}))
            self.assertIsNone(salida.primer_impedimento())
            self.assertEqual(salida.preparacion.version_esquema, "2.0")
            self.assertEqual([campo.valor_preparado for campo in salida.preparacion.campos], ["A-007"])
            self.assertEqual([item.variable_id for item in salida.clinica.resultados], ["clin_codigo_muestra"])
            self.assertEqual(salida.campos[0]["evidencias"][0]["fragmento"], "A-007")

    def test_compara_textos_literales_solo_con_antecedente_seleccionado(self):
        import fitz
        from src.cu04.orquestacion import ejecutar
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta

        def proponer(entrada):
            bloque = entrada.entrada.documentos[0].paginas[0].elementos[0]
            for variable in entrada.variables:
                valor = datos[variable.id]
                yield _propuesta(variable.id, [bloque.id], [_candidato("M1", valor, bloque.id, valor)])

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.json").write_text(json.dumps(lote("primario")))
            (root / "b.json").write_text(json.dumps(lote("secundario", omit_if_equal_to="primario")))
            pdf = root / "muestra.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((50, 50), "Codigos A-007 y A-008")
                doc.save(pdf)
            for datos, seleccion, esperado in (
                ({"clin_primario": "A-007", "clin_secundario": "A-007"}, {"primario", "secundario"}, None),
                ({"clin_primario": "A-007", "clin_secundario": "A-008"}, {"primario", "secundario"}, "A-008"),
                ({"clin_secundario": "A-007"}, {"secundario"}, None),
            ):
                salida = ejecutar([pdf], root, True, motor=MotorControlado(proponer),
                                  field_ids=frozenset(seleccion))
                self.assertIsNone(salida.primer_impedimento())
                self.assertEqual(salida.preparacion.campos[-1].valor_preparado, esperado)
                self.assertEqual(salida.campos[-1]["evidencias"][0]["fragmento"], datos["clin_secundario"])

    def test_texto_revisable_sin_longitud_de_destino(self):
        import fitz
        from datetime import UTC, datetime

        from src.cu04.orquestacion import ejecutar
        from src.cu04.revision import AutomaticBase, Command
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta

        def proponer(entrada):
            bloque, = entrada.entrada.documentos[0].paginas[0].elementos
            yield _propuesta("clin_codigo_muestra", [bloque.id], [
                _candidato("M1", "A-007", bloque.id, "A-007"),
            ])

        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "lote.json"
            config = lote()
            del config["fields"][0]["max_length"]
            config["fields"][0]["review_only"] = True
            path.write_text(json.dumps(config))
            pdf = root / "muestra.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((50, 50), "Codigo: A-007")
                doc.save(pdf)
            run = ejecutar([pdf], path, True, motor=MotorControlado(proponer),
                          field_ids=frozenset({"codigo_muestra"}))
            self.assertIsNone(run.primer_impedimento())
            self.assertEqual(run.campos[0]["estado_preparacion"], "pendiente")
            base = AutomaticBase(run.documental, run.clinica, run.preparacion, run.configuracion_completa, run.campos)
            decision = base.apply(base.initial("ejecucion"), Command(
                "codigo_muestra", 0, "correct", {"kind": "text", "value": "A-008"},
            ), actor="revisor", now=datetime.now(UTC))
            snapshot = base.snapshot_json(decision.review)
            self.assertEqual(snapshot["decisions"][0]["value"]["value"], "A-008")
            self.assertEqual(snapshot["reviewedSet"]["assignments"], [])

    def test_aceptar_texto_revisable_requiere_un_candidato_inequivoco(self):
        from datetime import UTC, datetime

        from src.cu04.orquestacion import ejecutar
        from src.cu04.revision import AutomaticBase, Command
        from src.cu04.web.presentation import present_result
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta
        from tests.test_cu04_upload import pdf_sintetico

        campo = "codigo_muestra"
        casos = (
            ("afirmado", "respaldado", "A-007"),
            ("contradictorio", "contradictorio", None),
            ("sospechado", "respaldado", None),
            ("temporal_pendiente", "respaldado", None),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "lote.json"
            path.write_text(json.dumps(lote(max_length=None, review_only=True)))
            pdf = root / "muestra.pdf"
            pdf.write_bytes(pdf_sintetico("Códigos de muestra: A-007 y A-008"))

            for caso, estado, esperado in casos:
                with self.subTest(caso=caso):
                    def proponer(entrada):
                        bloque, = entrada.entrada.documentos[0].paginas[0].elementos
                        polaridad = "sospechada" if caso == "sospechado" else "afirmada"
                        menciones = [_candidato("M1", "A-007", bloque.id, "A-007", polaridad=polaridad)]
                        if caso == "contradictorio":
                            menciones.append(_candidato("M2", "A-008", bloque.id, "A-008"))
                        propuesta = _propuesta(f"clin_{campo}", [bloque.id], menciones)
                        datos = propuesta.model_dump()
                        if caso == "contradictorio":
                            datos["relaciones"] = [{"primera_id": "M1", "segunda_id": "M2", "tipo": "contradiccion"}]
                        datos["seleccion_temporal_pendiente"] = caso == "temporal_pendiente"
                        yield type(propuesta).model_validate(datos)

                    run = ejecutar([pdf], path, True, motor=MotorControlado(proponer),
                                   field_ids=frozenset({campo}))
                    self.assertIsNone(run.primer_impedimento())
                    vista, = present_result("ensayo", run, uploaded=True).fields
                    self.assertEqual(vista.clinicalState, estado)
                    self.assertEqual((vista.value, vista.displayValue), (esperado, esperado))
                    self.assertEqual(vista.preparationState, "pendiente")
                    self.assertIsNone(run.preparacion.campos[0].valor_preparado)
                    self.assertEqual([cita.fragmento for cita in vista.evidence],
                                     ["A-007", "A-008"] if caso == "contradictorio" else ["A-007"])
                    base = AutomaticBase(run.documental, run.clinica, run.preparacion,
                                         run.configuracion_completa, run.campos)
                    operacion = base.apply(base.initial("ensayo"), Command(campo, 0, "accept"),
                                           actor="revisor", now=datetime.now(UTC))
                    snapshot = base.snapshot_json(operacion.review)
                    decision, = snapshot["decisions"]
                    valor = {"kind": "text", "value": esperado} if esperado is not None else None
                    self.assertEqual(decision["kind"], "accept" if valor else "leave_empty")
                    self.assertEqual((decision["originalValue"], decision["value"]), (valor, valor))
                    self.assertEqual(decision["displayValue"], esperado)
                    self.assertTrue(decision["originalOrigins"])
                    self.assertEqual(snapshot["fields"][0]["validation"], "validado" if valor else "sin_valor")
                    self.assertEqual(snapshot["reviewedSet"]["assignments"], [])

    def test_correcciones_iguales_conservan_decision_y_omiten_el_valor_dependiente(self):
        from datetime import UTC, datetime

        from src.cu04.orquestacion import ejecutar
        from src.cu04.revision import AutomaticBase, Command
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta
        from tests.test_cu04_upload import pdf_sintetico

        def proponer(entrada):
            bloque, = entrada.entrada.documentos[0].paginas[0].elementos
            for variable, valor in zip(entrada.variables, ("0001", "0002"), strict=True):
                yield _propuesta(variable.id, [bloque.id], [_candidato("M1", valor, bloque.id, valor)])

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "1.json").write_text(json.dumps(lote("primario")))
            (root / "2.json").write_text(json.dumps(lote("secundario", omit_if_equal_to="primario")))
            pdf = root / "muestra.pdf"
            pdf.write_bytes(pdf_sintetico("Codigos 0001 y 0002"))
            run = ejecutar([pdf], root, True, motor=MotorControlado(proponer),
                           field_ids=frozenset({"primario", "secundario"}))
            base = AutomaticBase(run.documental, run.clinica, run.preparacion, run.configuracion_completa, run.campos)

            def corregir(review, field, value):
                return base.apply(review, Command(field, review.version, "correct", {"kind": "text", "value": value}),
                                  actor="ensayo", now=datetime.now(UTC)).review

            inicial = base.initial("ejecucion")
            for field, equal in (("primario", "0002"), ("secundario", "0001")):
                with self.subTest(corregido=field):
                    review = corregir(inicial, field, equal)
                    snapshot = base.snapshot_json(review)
                    self.assertEqual([item["validation"] for item in snapshot["fields"]], ["validado", "sin_valor"])
                    self.assertIn("duplicidad literal", snapshot["fields"][1]["incorporation"]["reason"])
                    decision, = snapshot["decisions"]
                    self.assertEqual(decision["value"]["value"], equal)
                    self.assertTrue(decision["originalOrigins"])
            review = corregir(corregir(inicial, "secundario", "0001"), "primario", "0003")
            snapshot = base.snapshot_json(review)
            self.assertEqual(snapshot["fields"][1]["invalidation"]["previousDecision"]["value"]["value"], "0001")
            self.assertEqual(snapshot["fields"][1]["validation"], "sin_valor")
            review = corregir(review, "secundario", "0001")
            self.assertEqual(base.snapshot_json(review)["fields"][1]["validation"], "validado")
