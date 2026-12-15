import unittest

from src.cu04.config import CampoRCP
from src.cu04.contracts.clinico import (
    Mencion, Evidencia, ResultadoClinico, Cobertura,
)
from src.cu04.contracts.documental import ReferenciaDocumental
from src.cu04.rcp import proyectar_mencion_revisable


class SugerenciasTest(unittest.TestCase):

    def setUp(self):
        self.regla = CampoRCP(
            id="tratamiento",
            kind="dropdown",
            rule_ref="R1",
            options={"1": "Cirugía", "2": "Quimioterapia"},
        )

        self.mencion = Mencion(
            id="M1",
            rol="contextual",
            sujeto="paciente",
            polaridad="afirmada",
            valor="Quimioterapia",
            evidencias=[
                Evidencia(
                    referencia=ReferenciaDocumental(
                        documento_id="D1",
                        pagina=1,
                        elemento_id="B1",
                    ),
                    fragmento="El paciente recibió quimioterapia.",
                    aporta=["mencion"],
                )
            ],
        )

    def proyectar(self, mencion):
        resultado = ResultadoClinico(
            id="C1",
            variable_id="tratamiento",
            definicion_ref="R1",
            estado="no_encontrado",
            motivo="Sin candidato aplicable",
            menciones=[mencion],
            cobertura=Cobertura(
                documentos_evaluados=["D1"],
                desenlace_busqueda="terminada",
            ),
        )

        return proyectar_mencion_revisable(
            self.regla, resultado, mencion.id
        )

    def test_contextual_con_valor(self):
        sugerencia = self.proyectar(self.mencion)

        self.assertIsNotNone(sugerencia)
        self.assertEqual(sugerencia["valor"], 2)
        self.assertEqual(sugerencia["origen"]["mencion_id"], "M1")

    def test_familiar_excluido(self):
        mencion = self.mencion.model_copy(
            update={"sujeto": "familiar"}
        )
        self.assertIsNone(self.proyectar(mencion))

    def test_valor_ausente(self):
        mencion = self.mencion.model_copy(
            update={"valor": None}
        )
        self.assertIsNone(self.proyectar(mencion))

    def test_opcion_invalida(self):
        mencion = self.mencion.model_copy(
            update={"valor": "Opción inexistente"}
        )
        self.assertIsNone(self.proyectar(mencion))
    def test_tratamiento_planificado(self):
        mencion = self.mencion.model_copy(
            update={"temporalidad": "planificado"}
        )
        self.assertIsNone(self.proyectar(mencion))

    def test_afirmacion_sola_no_acredita_tratamiento_realizado(self):
        for cita in ("Quimioterapia.", "Se programó quimioterapia.", "No recibió quimioterapia.",
                     "Antecedente de quimioterapia recibida."):
            with self.subTest(cita=cita):
                evidencia = self.mencion.evidencias[0].model_copy(update={"fragmento": cita})
                self.assertIsNone(self.proyectar(self.mencion.model_copy(update={"evidencias": [evidencia]})))

    def test_tratamiento_sin_complicaciones_y_otro_tumor(self):
        self.regla.clinical_scope = "Tratamiento del tumor efectivamente realizado"
        for cita, esperada in (
            ("Recibió quimioterapia sin complicaciones.", True),
            ("Recibió quimioterapia para otro tumor.", False),
            ("No recibió quimioterapia.", False),
        ):
            with self.subTest(cita=cita):
                evidencia = self.mencion.evidencias[0].model_copy(update={"fragmento": cita})
                mencion = self.mencion.model_copy(update={"evidencias": [evidencia]})
                self.assertEqual(self.proyectar(mencion) is not None, esperada)

    def test_sujeto_indeterminado(self):
        mencion = self.mencion.model_copy(
            update={"sujeto": "no_determinado"}
        )
        self.assertIsNone(self.proyectar(mencion))

    def test_mencion_negada(self):
        mencion = self.mencion.model_copy(
            update={"polaridad": "negada"}
        )
        self.assertIsNone(self.proyectar(mencion))

    def test_sin_evidencias(self):
        mencion = self.mencion.model_copy(
            update={"evidencias": []}
        )
        self.assertIsNone(self.proyectar(mencion))

class SugerenciasIntegracionTest(unittest.TestCase):

    def test_sugerencia_no_modifica_valor_automatico(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from src.cu04.orquestacion import ejecutar
        from src.cu04.web.presentation import present_result
        from tests.test_cu04_lotes import lote
        from tests.test_cu04_upload import pdf_sintetico
        from tests.test_cu04_categoricos import (
            MotorControlado, _candidato, _propuesta,
        )

        def proponer(entrada):
            bloque, = entrada.entrada.documentos[0].paginas[0].elementos

            mencion = _candidato(
                "M1", "Quimioterapia", bloque.id,
                "El paciente recibió quimioterapia."
            )
            mencion["rol"] = "contextual"

            yield _propuesta(
                "clin_tratamiento",
                [bloque.id],
                [mencion],
            )

        with TemporaryDirectory() as directory:
            root = Path(directory)

            config = root / "lote.json"
            config.write_text(json.dumps(lote(
                "tratamiento",
                kind="dropdown",
                options={"1": "Cirugía", "2": "Quimioterapia", "99": "Sin dato"},
                absence_codes=[99], absence={"code": 99, "rule_ref": "R/ausencia"},
            )))

            pdf = root / "sintetico.pdf"
            pdf.write_bytes(pdf_sintetico(
                "El paciente recibió quimioterapia."
            ))

            run = ejecutar(
                [pdf], config, True,
                motor=MotorControlado(proponer),
                field_ids=frozenset({"tratamiento"}),
            )

            self.assertIsNone(run.primer_impedimento())

            vista, = present_result(
                "ensayo", run, uploaded=True
            ).fields

            self.assertIsNone(vista.value)
            self.assertIsNone(
                run.preparacion.campos[0].valor_preparado
            )
            self.assertEqual(vista.clinicalState, "no_encontrado")

            sugerencias = getattr(vista, "suggestions", [])
            self.assertEqual(len(sugerencias), 1)
            self.assertEqual(sugerencias[0].value, 2)
            self.assertEqual(
                sugerencias[0].displayValue, "Quimioterapia"
            )
            self.assertEqual(sugerencias[0].mentionId, "M1")

            from datetime import UTC, datetime
            from src.cu04.revision import AutomaticBase, Command, InvalidValue

            base = AutomaticBase(run.documental, run.clinica, run.preparacion,
                                 run.configuracion_completa, run.campos)
            initial = base.initial("ensayo")
            self.assertEqual(base.reviewed_set(initial).assignments, ())
            contexto = {"actor": "revisora", "now": datetime.now(UTC)}
            with self.assertRaises(InvalidValue):
                base.apply(initial, Command("tratamiento", 0, "confirm_suggestion",
                                            suggestion_origin=("C1", "ajena")), **contexto)
            confirmed = base.apply(initial, Command("tratamiento", 0, "confirm_suggestion",
                                                   suggestion_origin=("C1", "M1")), **contexto).review
            [decision] = base.snapshot_json(confirmed)["decisions"]
            self.assertEqual(decision["value"], {"kind": "code", "value": "2"})
            self.assertIsNone(decision["originalValue"])
            self.assertEqual(decision["source"], "humana")
            self.assertEqual(decision["suggestionOrigins"], [{"resultId": "C1", "mentionId": "M1"}])
            self.assertEqual(base.reviewed_set(confirmed).assignments, ())
            undone = base.apply(confirmed, Command("tratamiento", 1, "undo"), **contexto).review
            self.assertEqual(undone.decisions, ())

    def test_checkbox_acumula_confirmaciones_sin_negaciones_implicitas(self):
        import json
        from datetime import UTC, datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from src.cu04.orquestacion import ejecutar
        from src.cu04.revision import AutomaticBase, Command
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta
        from tests.test_cu04_lotes import lote
        from tests.test_cu04_upload import pdf_sintetico

        cita = "El paciente recibió quimioterapia, radioterapia y cirugía."
        def proponer(entrada):
            bloque, = entrada.entrada.documentos[0].paginas[0].elementos
            yield _propuesta("clin_tratamiento", [bloque.id], [
                {**_candidato(id_, valor, bloque.id, cita), "rol": "candidato" if id_ == "M0" else "contextual"}
                for id_, valor in (("M0", "Cirugía"), ("M1", "Quimioterapia"), ("M2", "Radioterapia"))
            ])

        with TemporaryDirectory() as carpeta:
            pdf = Path(carpeta) / "sintetico.pdf"
            config = pdf.with_suffix(".json")
            pdf.write_bytes(pdf_sintetico(cita))
            config.write_text(json.dumps(lote("tratamiento", kind="checkbox", options={
                "1": "Quimioterapia", "2": "Radioterapia", "3": "Cirugía",
            })))
            run = ejecutar([pdf], config, True, motor=MotorControlado(proponer),
                           field_ids=frozenset({"tratamiento"}))
        from src.cu04.web.presentation import present_result
        self.assertIsNone(run.primer_impedimento())
        [field] = present_result("ensayo", run, uploaded=True).fields
        self.assertEqual(field.value, [3])
        self.assertEqual([s.mentionId for s in field.suggestions], ["M1", "M2"])
        base = AutomaticBase(run.documental, run.clinica, run.preparacion, run.configuracion_completa, run.campos)
        review = base.initial("ensayo")
        from src.cu04.web.review_requests import parse_command

        command = parse_command(json.dumps({
            "fieldId": "tratamiento", "expectedVersion": 0, "kind": "confirm_suggestion",
            "suggestionOrigins": [{"resultId": "C1", "mentionId": id_} for id_ in ("M1", "M2")],
        }).encode())
        review = base.apply(review, command, actor="revisora", now=datetime.now(UTC)).review
        self.assertEqual(review.version, 1)
        [decision] = base.snapshot_json(review)["decisions"]
        self.assertEqual(decision["value"]["options"], {"1": "si", "2": "si", "3": "sin_determinar"})
        self.assertEqual([o["mentionId"] for o in decision["suggestionOrigins"]], ["M1", "M2"])
        self.assertEqual(decision["originalValue"]["options"]["3"], "si")
        self.assertIn({"resultId": "C1", "mentionId": "M0"}, decision["originalOrigins"])

        from src.cu04.revision import InvalidValue
        with self.assertRaises(InvalidValue):
            base.apply(review, Command("tratamiento", review.version, "confirm_suggestion",
                                       suggestion_origins=(("C1", "M1"), ("C1", "inexistente"))),
                       actor="revisora", now=datetime.now(UTC))
        self.assertEqual(review.version, 1)
        updated = base.apply(review, Command("tratamiento", review.version, "confirm_suggestion",
                                             suggestion_origins=(("C1", "M2"),)),
                             actor="revisora", now=datetime.now(UTC)).review
        [updated_decision] = base.snapshot_json(updated)["decisions"]
        self.assertEqual(updated_decision["value"]["options"],
                         {"1": "sin_determinar", "2": "si", "3": "sin_determinar"})

        edit = parse_command(json.dumps({
            "fieldId": "tratamiento", "expectedVersion": updated.version, "kind": "correct",
            "value": {"kind": "checkbox", "options": {"1": "no", "2": "si", "3": "sin_determinar"}},
            "suggestionOrigins": [{"resultId": "C1", "mentionId": "M2"}],
        }).encode())
        edited = base.apply(updated, edit, actor="revisora", now=datetime.now(UTC)).review
        [edited_decision] = base.snapshot_json(edited)["decisions"]
        self.assertEqual(edited_decision["suggestionOrigins"], [{"resultId": "C1", "mentionId": "M2"}])
        self.assertEqual(edited_decision["value"], edit.value)

        from src.cu04.revision import InvalidCommand
        corrected = base.apply(review, Command("tratamiento", review.version, "correct",
                                               {"kind": "checkbox", "options": {"1": "no", "2": "no", "3": "si"}}),
                               actor="revisora", now=datetime.now(UTC)).review
        with self.assertRaises(InvalidCommand):
            base.apply(corrected, Command("tratamiento", corrected.version, "confirm_suggestion",
                                          suggestion_origin=("C1", "M1")),
                       actor="revisora", now=datetime.now(UTC))

    def test_api_identifica_mencion_sin_aceptar_un_valor_del_cliente(self):
        from src.cu04.revision import InvalidCommand
        from src.cu04.web.review_requests import parse_command

        body = b'{"kind":"confirm_suggestion","fieldId":"tratamiento","expectedVersion":0,"suggestionOrigin":{"resultId":"C1","mentionId":"M1"}}'
        self.assertEqual(parse_command(body).suggestion_origin, ("C1", "M1"))
        with self.assertRaises(InvalidCommand):
            parse_command(body[:-1] + b',"value":2}')
