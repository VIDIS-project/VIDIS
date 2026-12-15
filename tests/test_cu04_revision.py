import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.cu04 import rcp
from src.cu04.contracts import clinico, documental

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"


def sources_with(change):
    data = json.loads((FIXTURES / "revision-rcp2-sources.json").read_text())
    change(data["configuracion"], data["clinica"])
    doc = documental.desde_datos(data["documental"])
    cli = clinico.desde_datos(data["clinica"], doc)
    prepared, fields = rcp.preparar(doc, cli, data["configuracion"])
    prepared = rcp.verificar_preparacion(prepared, doc, cli, data["configuracion"])
    return doc, cli, prepared, data["configuracion"], fields


def sources():
    return sources_with(lambda config, clinical: None)


NOW = datetime(2026, 12, 4, 20, tzinfo=timezone.utc)


class RevisionTests(unittest.TestCase):
    def setUp(self):
        from src.cu04 import revision
        self.revision = revision
        self.base = revision.AutomaticBase(*sources(), configuration_ref="fixture/revision-rcp2")
        self.initial = self.base.initial("run-sintetico")

    def apply(self, state, field, kind, value=None, version=None):
        command = self.revision.Command(field, state.version if version is None else version, kind, value)
        return self.base.apply(state, command, actor="revisor-sintetico", now=NOW).review

    def test_accept_keeps_automatic_package_and_original_references(self):
        automatic = self.base.preparation.model_dump(mode="json")
        state = self.apply(self.initial, "usos_material", "accept")
        self.assertEqual(self.initial.version, 0)
        self.assertEqual(self.initial.decisions, ())
        self.assertEqual(state.version, 1)
        decision, = state.decisions
        self.assertEqual(decision.value.to_json(), {
            "kind": "checkbox", "options": {"2": "si", "6": "no", "8": "sin_determinar"},
        })
        self.assertEqual(decision.original_value, decision.value)
        self.assertEqual(decision.original_origins, (("C_usos_material", "M1"), ("C_usos_material", "M2")))
        self.assertEqual((decision.actor, decision.decided_at), ("revisor-sintetico", NOW))
        self.base.preparation.campos.clear()
        self.base.configuration["fields"].clear()
        self.assertEqual(self.base.preparation.model_dump(mode="json"), automatic)
        self.assertEqual(len(self.base.configuration["fields"]), 3)

    def test_sugerencia_confirmada_respeta_incorporacion_parcial_e_invalidacion(self):
        def contextual(config, clinical):
            resultado = next(r for r in clinical["resultados"] if r["variable_id"] == "usos_material")
            resultado.update(estado="ambiguo_o_insuficiente", motivo="Requiere revisión")
            for mencion in resultado["menciones"]:
                mencion["rol"] = "contextual"

        self.base = self.revision.AutomaticBase(*sources_with(contextual))
        self.initial = self.base.initial("run-sintetico")
        state = self.apply(self.initial, "material_presente", "accept")
        self.assertNotIn("usos_material", [a["fieldId"] for a in self.base.reviewed_set(state).assignments])
        command = self.revision.Command("usos_material", state.version, "confirm_suggestion",
                                        suggestion_origin=("C_usos_material", "M1"))
        state = self.base.apply(state, command, actor="revisor-sintetico", now=NOW).review
        [assignment] = [a for a in self.base.reviewed_set(state).assignments if a["fieldId"] == "usos_material"]
        self.assertEqual(assignment["source"], "humana")
        self.assertEqual(assignment["options"], [{
            "optionCode": "2", "value": 1, "origins": [{"resultId": "C_usos_material", "mentionId": "M1"}],
        }])
        state = self.apply(state, "material_presente", "correct", {"kind": "code", "value": "0"})
        self.assertEqual(state.invalidations[0].previous_decision.suggestion_origins, (("C_usos_material", "M1"),))
        self.assertNotIn("usos_material", [a["fieldId"] for a in self.base.reviewed_set(state).assignments])

    def test_confirm_empty_reject_undo_and_noops(self):
        state = self.apply(self.initial, "fecha_hito", "accept")
        decision, = state.decisions
        self.assertEqual((decision.kind, decision.original_value, decision.value), ("leave_empty", None, None))
        self.assertEqual(decision.original_origins, (("C_fecha_hito", "M1"), ("C_fecha_hito", "M2")))
        self.assertIs(self.apply(state, "fecha_hito", "leave_empty"), state)
        state = self.apply(state, "fecha_hito", "reject")
        self.assertEqual((state.version, state.decisions[0].kind), (2, "reject"))
        state = self.apply(state, "fecha_hito", "undo")
        self.assertEqual((state.version, state.decisions), (3, ()))
        self.assertIs(self.apply(state, "fecha_hito", "undo"), state)

    def test_invalid_and_stale_commands_leave_review_unchanged(self):
        state = self.apply(self.initial, "fecha_hito", "correct", {"kind": "date_dmy", "value": "1/2/2000"})
        self.assertEqual(state.decisions[0].value.to_json(), {"kind": "date_dmy", "value": "01/02/2000"})
        self.assertIs(self.apply(state, "fecha_hito", "correct", {"kind": "date_dmy", "value": "01/02/2000"}), state)
        with self.assertRaises(self.revision.InvalidValue):
            self.apply(state, "fecha_hito", "correct", {"kind": "date_dmy", "value": "31/02/2000"})
        with self.assertRaises(self.revision.VersionConflict):
            self.apply(state, "fuera_de_seleccion", "undo", version=0)
        self.assertEqual((state.version, state.decisions[0].version), (1, 1))

    def test_published_sequence_produces_the_exact_reviewed_set(self):
        exchange = json.loads((FIXTURES / "revision-http-examples.json").read_text())["exchange"]
        state = self.initial
        for item in exchange[1:8]:
            request = item["request"]
            if request and item["status"] != 200:
                error = self.revision.InvalidValue if item["status"] == 422 else self.revision.VersionConflict
                with self.assertRaises(error):
                    self.apply(state, request["fieldId"], request["kind"], request.get("value"),
                               request["expectedVersion"])
                continue
            if request:
                previous = state
                state = self.apply(state, request["fieldId"], request["kind"], request.get("value"),
                                   request["expectedVersion"])
                if not item["response"]["changed"]:
                    self.assertIs(state, previous)
            expected = item["response"].get("review", item["response"])
            actual = self.base.snapshot_json(state)
            self.assertEqual(actual["reviewedSet"], expected["reviewedSet"], item["case"])
            for field, expectation in zip(actual["fields"], expected["fields"], strict=True):
                for key in ("fieldId", "state", "validation"):
                    self.assertEqual(field[key], expectation[key])
                for key in ("visibility", "incorporation"):
                    self.assertEqual(field[key]["state"], expectation[key]["state"])
                    if expectation[key]["condition"]:
                        self.assertEqual(field[key]["condition"]["operands"], expectation[key]["condition"]["operands"])

    def test_checkbox_dependency_invalidates_transitively_only_on_operand_change(self):
        def configure(config, _):
            field = config["fields"][2]
            field["incorporation"] = {"rule_ref": "sintetico/inc/fecha", "expression": "[usos_material(6)] = '0'"}
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        state = self.base.initial("run-sintetico")
        state = self.apply(state, "usos_material", "accept")
        state = self.apply(state, "fecha_hito", "correct", {"kind": "date_dmy", "value": "1/2/2000"})
        state = self.apply(state, "material_presente", "accept")
        self.assertEqual(len(state.decisions), 3)
        state = self.apply(state, "material_presente", "reject")
        actual = self.base.snapshot_json(state)
        self.assertEqual([d["fieldId"] for d in actual["decisions"]], ["material_presente"])
        for field in actual["fields"][1:]:
            self.assertEqual(field["invalidation"]["causedByFieldId"], "material_presente")
            self.assertEqual(field["invalidation"]["atVersion"], 4)
            self.assertEqual(field["incorporation"]["condition"]["state"], "no_evaluable")
        state = self.apply(state, "material_presente", "undo")
        self.assertIsNotNone(self.base.snapshot_json(state)["fields"][1]["invalidation"])
        state = self.apply(state, "usos_material", "undo")
        self.assertIsNone(self.base.snapshot_json(state)["fields"][1]["invalidation"])
        self.assertEqual(self.base.snapshot_json(state)["reviewedSet"]["assignments"], [])

    def test_explicit_checkbox_no_with_zero_marks_remains_a_proposal(self):
        def configure(_, clinical):
            result = clinical["resultados"][1]
            result["menciones"] = result["menciones"][1:]
            result["estado"] = "negacion_documentada"
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        state = self.apply(self.base.initial("run"), "usos_material", "accept")
        self.assertEqual(state.decisions[0].kind, "accept")
        assignment, = self.base.snapshot_json(state)["reviewedSet"]["assignments"]
        self.assertEqual(assignment["options"], [{
            "optionCode": "6", "value": 0, "origins": [{"resultId": "C_usos_material", "mentionId": "M2"}],
        }])

    def test_partial_without_permission_and_indeterminate_operand_stay_pending(self):
        def configure(config, _):
            config["fields"][1]["incorporation"]["allow_partial"] = False
            config["fields"][2]["incorporation"] = {"rule_ref": "fecha", "expression": "[usos_material(8)] = '0'"}
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        state = self.apply(self.base.initial("run"), "usos_material", "accept")
        state = self.apply(state, "fecha_hito", "correct", {"kind": "date_dmy", "value": "29/2/2000"})
        result = self.base.snapshot_json(state)
        self.assertEqual(result["reviewedSet"]["assignments"], [])
        self.assertEqual(result["fields"][1]["incorporation"]["state"], "pendiente")
        self.assertEqual(result["fields"][2]["incorporation"]["condition"]["operands"], [
            {"fieldId": "usos_material", "optionCode": "8", "value": None, "source": "desconocida"},
        ])
        self.assertEqual(result["fields"][2]["state"], "corrected")
        with self.assertRaises(self.revision.InvalidValue):
            self.apply(state, "usos_material", "correct", {"kind": "checkbox", "options": {"2": "no"}})
        state = self.apply(state, "usos_material", "correct", {
            "kind": "checkbox", "options": {"2": "no", "6": "no", "8": "no"},
        })
        result = self.base.snapshot_json(state)
        self.assertEqual(result["fields"][2]["state"], "pending")
        self.assertEqual(result["reviewedSet"]["assignments"][0]["options"], [
            {"optionCode": code, "value": 0,
             "origins": [{"resultId": "C_usos_material", "mentionId": "M2"}] if code == "6" else []}
            for code in ("2", "6", "8")
        ])

    def test_checkbox_with_every_option_unknown_has_no_usable_value(self):
        state = self.apply(self.initial, "usos_material", "correct", {
            "kind": "checkbox", "options": {"2": "sin_determinar", "6": "sin_determinar", "8": "sin_determinar"},
        })
        result = self.base.snapshot_json(state)
        self.assertEqual(result["fields"][1]["state"], "corrected")
        self.assertEqual(result["fields"][1]["validation"], "sin_valor")
        self.assertEqual(result["reviewedSet"]["assignments"], [])

    def test_numeric_value_keeps_decimal_precision_and_configured_bounds(self):
        def configure(config, _):
            field = config["fields"][2]
            field.update(kind="number", unit="mm", minimum=-1, maximum=1, precision=30,
                         incorporation={"rule_ref": "medida", "additional_rule": "no_aplica"})
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        initial = self.base.initial("run")
        decimal = "0.123456789012345678901234567891"
        state = self.apply(initial, "fecha_hito", "correct", {"kind": "number", "value": "+00" + decimal[1:]})
        self.assertEqual(self.base.snapshot_json(state)["reviewedSet"]["assignments"][0]["value"]["value"], decimal)
        for raw in ("1.0001", "0." + "1" * 31, "1e-1", "NaN", "Infinity", "-2", 0):
            with self.subTest(raw=raw), self.assertRaises(self.revision.InvalidValue):
                self.apply(state, "fecha_hito", "correct", {"kind": "number", "value": raw})

    def test_documentary_absence_is_only_accepted_from_verified_sources(self):
        def configure(config, clinical):
            field = config["fields"][0]
            field.update(kind="dropdown", absence_codes=[9], absence={"code": 9, "rule_ref": "ausencia"})
            field["options"]["9"] = "No consta"
            result = clinical["resultados"][0]
            result.update(estado="no_encontrado", menciones=[], motivo="No se documenta material.")
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        initial = self.base.initial("run")
        with self.assertRaises(self.revision.InvalidValue):
            self.apply(initial, "material_presente", "correct", {"kind": "code", "value": "9"})
        state = self.apply(initial, "material_presente", "accept")
        assignment, = self.base.snapshot_json(state)["reviewedSet"]["assignments"]
        self.assertEqual(assignment["value"], {"kind": "code", "value": "9"})
        self.assertEqual(assignment["origins"], [{"resultId": "C_material_presente", "mentionId": None}])

    def test_circular_and_unsupported_rules_are_conservative(self):
        def configure(config, _):
            config["fields"][0]["incorporation"] = {"rule_ref": "ciclo", "expression": "[usos_material(2)] = '1'"}
            config["fields"][2]["incorporation"] = {"rule_ref": "sintaxis", "expression": "today()"}
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        state = self.apply(self.base.initial("run"), "material_presente", "accept")
        state = self.apply(state, "usos_material", "accept")
        state = self.apply(state, "fecha_hito", "correct", {"kind": "date_dmy", "value": "1/2/2000"})
        result = self.base.snapshot_json(state)
        self.assertEqual(result["reviewedSet"]["assignments"], [])
        for field in result["fields"]:
            self.assertEqual(field["incorporation"]["condition"]["state"], "no_evaluable")

    def test_unselected_field_is_unknown_even_if_clinical_sources_include_it(self):
        doc, cli, _, config, _ = sources()
        prepared, fields = rcp.preparar(doc, cli, config, field_ids=frozenset({"usos_material"}))
        self.base = self.revision.AutomaticBase(doc, cli, prepared, config, fields)
        state = self.apply(self.base.initial("run"), "usos_material", "accept")
        result = self.base.snapshot_json(state)
        field, = result["fields"]
        self.assertEqual(field["incorporation"]["condition"]["operands"], [
            {"fieldId": "material_presente", "optionCode": None, "value": None, "source": "desconocida"},
        ])
        self.assertEqual(result["reviewedSet"]["assignments"], [])

    def test_ambiguous_clinical_state_and_literal_text_are_preserved(self):
        def configure(config, clinical):
            field = config["fields"][2]
            field.update(kind="text", max_length=6)
            result = clinical["resultados"][2]
            result.update(estado="ambiguo_o_insuficiente", seleccion_temporal_pendiente=False, relaciones=[])
        self.base = self.revision.AutomaticBase(*sources_with(configure))
        state = self.apply(self.base.initial("run"), "fecha_hito", "accept")
        self.assertEqual(state.decisions[0].kind, "leave_empty")
        for raw in ("       ", "excesivo"):
            with self.assertRaises(self.revision.InvalidValue):
                self.apply(state, "fecha_hito", "correct", {"kind": "text", "value": raw})
        state = self.apply(state, "fecha_hito", "correct", {"kind": "text", "value": "  A "})
        self.assertEqual(state.decisions[0].value.data, "  A ")
        self.assertEqual(self.base.clinical.resultados[2].estado, "ambiguo_o_insuficiente")
        self.assertEqual(self.base.snapshot_json(state)["reviewedSet"]["assignments"], [])

    def test_incomplete_or_special_definition_cannot_produce_a_reviewed_assignment(self):
        for changes in ({"kind": "calc"}, {"annotation": "@CALCTEXT"}, {"kind": "text"}, {"kind": None}):
            with self.subTest(changes=changes):
                def configure(config, _):
                    config["fields"][2].update(
                        changes, incorporation={"rule_ref": "especial", "additional_rule": "no_aplica"},
                    )
                self.base = self.revision.AutomaticBase(*sources_with(configure))
                state = self.base.initial("run")
                with self.assertRaises(self.revision.InvalidValue):
                    self.apply(state, "fecha_hito", "correct", {"kind": "text", "value": "Sintético"})
                state = self.apply(state, "fecha_hito", "accept")
                self.assertEqual(state.decisions[0].kind, "leave_empty")
                self.assertEqual(self.base.snapshot_json(state)["reviewedSet"]["assignments"], [])

    def test_code_correction_requires_a_canonical_configured_option(self):
        initial = self.initial
        for raw in ("01", "+1", "-0", "2", 1, None):
            with self.subTest(raw=raw), self.assertRaises(self.revision.InvalidValue):
                self.apply(initial, "material_presente", "correct", {"kind": "code", "value": raw})
        state = self.apply(initial, "material_presente", "correct", {"kind": "code", "value": "0"})
        self.assertEqual(state.decisions[0].value.to_json(), {"kind": "code", "value": "0"})
