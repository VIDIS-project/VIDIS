import csv
import io
import unittest

from src.cu04 import revision
from src.cu04.csv_export import ExportBlocked, SyntheticFormat, render_csv
from test_cu04_revision import NOW, sources_with


def export_format():
    return SyntheticFormat(
        destination="proyecto-ficticio", operations=("actualizacion", "alta"),
        context_columns=(("record", "id_ficticio"), ("event", "visita")),
        scalar_columns=(("material_presente", "material"), ("fecha_hito", "fecha")),
        checkbox_columns=(("usos_material", "2", "uso_2"), ("usos_material", "6", "uso_6"),
                          ("usos_material", "8", "uso_8")),
    )


class CsvExportTests(unittest.TestCase):
    def setUp(self):
        self.base = revision.AutomaticBase(*sources_with(lambda config, cli: None))
        self.state = self.base.initial("run-ficticio")

    def decide(self, field, kind="accept", value=None):
        self.state = self.base.apply(self.state, revision.Command(
            field, self.state.version, kind, value,
        ), actor="revisor-ficticio", now=NOW).review

    def render(self, *, operation="actualizacion", context=None, identity_confirmed=True, format=None):
        reviewed = self.base.reviewed_set(self.state)
        return render_csv(reviewed, format or export_format(), operation=operation,
                          context={"record": "F001", "event": "basal"} if context is None else context,
                          identity_confirmed=identity_confirmed)

    def test_only_reviewed_assignments_and_determined_options(self):
        self.decide("usos_material")
        self.decide("fecha_hito", "leave_empty")
        self.assertEqual(self.render(), b"id_ficticio,visita,uso_2,uso_6\r\nF001,basal,1,0\r\n")

    def test_negation_differs_from_absence_and_invalidates_checkbox(self):
        self.decide("usos_material")
        self.decide("material_presente", "correct", {"kind": "code", "value": "0"})
        self.assertEqual(self.render(), b"id_ficticio,visita,material\r\nF001,basal,0\r\n")
        self.decide("material_presente", "leave_empty")
        self.assert_blocked("empty_reviewed_set")

    def assert_blocked(self, code, **kwargs):
        with self.assertRaises(ExportBlocked) as raised:
            self.render(**kwargs)
        self.assertEqual(raised.exception.code, code)

    def test_without_review_or_with_unverified_or_incomplete_context(self):
        self.assert_blocked("empty_reviewed_set")
        self.decide("usos_material")
        for context in ({}, {"record": "F001"}, {"record": "", "event": "basal"},
                        {"record": "F001", "event": "basal", "extra": "X"}):
            with self.subTest(context=context):
                self.assert_blocked("invalid_export_context", context=context)
        self.assert_blocked("invalid_export_context", identity_confirmed=False)
        self.assert_blocked("invalid_export_context", operation="alta", context={"event": "basal"})
        self.assert_blocked("invalid_export_context", operation="alta_automatica")

    def test_checkbox_partial_without_rule_is_not_assignable(self):
        def configure(config, _):
            config["fields"][1]["incorporation"]["allow_partial"] = False
        self.base = revision.AutomaticBase(*sources_with(configure))
        self.decide("usos_material")
        self.assert_blocked("empty_reviewed_set")

    def test_date_literal_decimal_and_unsafe_cells(self):
        cases = (
            ("date_dmy", "1/2/2000", "01/02/2000", {}),
            ("text", 'á,"literal"\r\nsegunda línea', 'á,"literal"\r\nsegunda línea', {"max_length": 100}),
            ("number", "-0.1234567890123456789", "-0.1234567890123456789", {"precision": 25}),
            ("text", '\t=1+1', None, {"max_length": 100}),
            ("text", '  ＝1+1', None, {"max_length": 100}),
            ("text", '-1', None, {"max_length": 100}),
        )
        for kind, raw, expected, settings in cases:
            with self.subTest(raw=raw):
                def configure(config, _):
                    config["fields"][2].update(
                        kind=kind, incorporation={"rule_ref": "sintetico/fecha", "additional_rule": "no_aplica"},
                        **settings,
                    )
                self.base = revision.AutomaticBase(*sources_with(configure))
                self.state = self.base.initial("run-ficticio")
                self.decide("fecha_hito", "correct", {"kind": kind, "value": raw})
                if expected is None:
                    self.assert_blocked("unsafe_csv_value")
                else:
                    content = self.render(context={"record": "0001", "event": "basal"})
                    self.assertEqual(list(csv.reader(io.StringIO(content.decode(), newline=""))),
                                     [["id_ficticio", "visita", "fecha"], ["0001", "basal", expected]])
                    self.assert_blocked("unsafe_csv_value", context={"record": "+F001", "event": "basal"})

    def test_verified_documentary_absence_code_and_non_assignable_field(self):
        def configure(config, clinical):
            field = config["fields"][0]
            field.update(kind="dropdown", absence_codes=[9], absence={"code": 9, "rule_ref": "ausencia"})
            field["options"]["9"] = "No consta"
            clinical["resultados"][0].update(estado="no_encontrado", menciones=[], motivo="Sin dato ficticio.")
            config["fields"][2].update(kind="calc")
        self.base = revision.AutomaticBase(*sources_with(configure))
        with self.assertRaises(revision.InvalidValue):
            self.decide("fecha_hito", "correct", {"kind": "date_dmy", "value": "01/02/2000"})
        self.decide("material_presente")
        self.assertEqual(self.render(), b"id_ficticio,visita,material\r\nF001,basal,9\r\n")
