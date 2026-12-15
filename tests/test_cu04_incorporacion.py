import unittest
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from src.cu04 import incorporacion as inc
from src.cu04.redcap import WriteRejected, Destination, Metadata, RemoteError, RemoteField, RowContext
from src.cu04.revision import AutomaticBase, Command
from test_cu04_revision import NOW, sources, sources_with


DESTINATION = Destination("redcap-sintetico", "proyecto-ficticio")
CONTEXT = RowContext("SYN-001")
METADATA = Metadata(DESTINATION.project, "demo_id", False, (
    RemoteField("demo_id", "demo", "text"),
    RemoteField("usos_material", "demo", "checkbox", ("2", "6", "8")),
))
CURRENT = {"usos_material___2": "", "usos_material___6": ""}


class ClientDouble:
    def __init__(self):
        self.calls = []
        self.metadata = METADATA
        self.row = CURRENT.copy()
        self.read_error = None
        self.before_read = None
        self.after_write = lambda changes: self.row.update(changes)

    def read_metadata(self, destination):
        self.calls.append(("metadata", destination))
        return self.metadata

    def read_row(self, destination, metadata, context, columns):
        self.calls.append(("read", destination, context, columns))
        if self.before_read:
            self.before_read()
        if self.read_error:
            raise RemoteError(self.read_error)
        return self.row.copy()

    def update_existing(self, destination, metadata, context, changes):
        self.calls.append(("write", destination, context, changes.copy()))
        self.after_write(changes)

    @property
    def writes(self):
        return [call for call in self.calls if call[0] == "write"]


class IncorporationTests(unittest.TestCase):
    def setUp(self):
        self.base = AutomaticBase(*sources())
        self.initial = self.base.initial("run-sintetico")
        self.review = self.base.apply(self.initial, Command("usos_material", 0, "accept"),
                                      actor="actor-sintetico", now=NOW).review
        self.client = ClientDouble()

    def source(self, **changes):
        snapshot = self.base.snapshot_json(self.review)
        return replace(inc.UpdateSource(
            execution_id=self.review.execution_id, actor="actor-sintetico",
            snapshot=snapshot, configuration=self.base.configuration,
            destination=DESTINATION, context=CONTEXT, identity_verified=True,
            authorized=True, expected_metadata=METADATA,
            configuration_ref=self.base.configuration_ref,
        ), **changes)

    def test_missing_authority_or_review_stops_before_contact(self):
        for changes, expected in [
            ({"authorized": False}, "not_authorized"),
            ({"destination": None}, "missing_destination"),
            ({"identity_verified": False}, "identity_unverified"),
            ({"snapshot": self.base.snapshot_json(self.initial)}, "review_required"),
        ]:
            with self.subTest(case=expected):
                outcome = inc.prepare_update(self.source(**changes), self.client)
                self.assertEqual((outcome.state, outcome.code), ("no_autorizada" if not changes.get(
                    "authorized", True) else "bloqueada", expected))
                self.assertEqual(self.client.calls, [])

    def test_changed_metadata_blocks_before_reading_record(self):
        self.client.metadata = replace(METADATA, identifier="other_id")
        outcome = inc.prepare_update(self.source(), self.client)
        self.assertEqual((outcome.state, outcome.code), ("bloqueada", "metadata_changed"))
        self.assertEqual(self.client.calls, [("metadata", DESTINATION)])

    def test_missing_ambiguous_or_unreadable_row_blocks(self):
        for code in ("record_not_found", "ambiguous_record", "record_unconfirmed"):
            with self.subTest(code=code):
                self.client.read_error = code
                outcome = inc.prepare_update(self.source(), self.client)
                self.assertEqual((outcome.state, outcome.code), ("bloqueada", code))
                self.assertEqual(self.client.calls[-1][0], "read")

    def test_repeating_instrument_requires_instance(self):
        metadata = replace(METADATA, repetitions=(("", "demo"),))
        self.client.metadata = metadata
        outcome = inc.prepare_update(self.source(expected_metadata=metadata), self.client)
        self.assertEqual((outcome.state, outcome.code), ("bloqueada", "invalid_row_context"))
        self.assertEqual(self.client.calls, [("metadata", DESTINATION)])

    def test_exact_checkbox_diff_keeps_explicit_zero_and_omits_pending(self):
        outcome = inc.prepare_update(self.source(), self.client)
        self.assertEqual(outcome.state, "pendiente_confirmacion")
        self.assertEqual([(item.column, item.previous, item.proposed, item.kind) for item in outcome.diff], [
            ("usos_material___2", None, "1", "relleno"),
            ("usos_material___6", None, "0", "relleno"),
        ])
        self.assertEqual(self.client.calls[-1][-1], ("usos_material___2", "usos_material___6"))
        self.assertIn(("usos_material", "8", "indeterminada"),
                      [(item.field_id, item.option, item.reason) for item in outcome.exclusions])
        self.assertIn(("material_presente", None, "pending"),
                      [(item.field_id, item.option, item.reason) for item in outcome.exclusions])

    def test_checkbox_equal_zero_and_unknown_are_distinct(self):
        self.client.row = {"usos_material___2": 1, "usos_material___6": 0}
        outcome = inc.prepare_update(self.source(), self.client)
        self.assertEqual(outcome.state, "sin_cambios")
        self.assertEqual([item.previous for item in outcome.diff], ["1", "0"])
        del self.client.row["usos_material___6"]
        outcome = inc.prepare_update(self.source(), self.client)
        self.assertEqual((outcome.state, outcome.code), ("bloqueada", "remote_value_unknown"))
        self.assertEqual(outcome.diff[-1].kind, "desconocido")

    def test_partial_checkbox_without_rule_is_not_incorporable(self):
        config = self.base.configuration
        config["fields"][1]["incorporation"]["allow_partial"] = False
        outcome = inc.prepare_update(self.source(configuration=config), self.client)
        self.assertEqual((outcome.state, outcome.code), ("bloqueada", "invalid_assignment"))

    def set_scalar_review(self, name, kind, value, **attributes):
        def configure(config, _clinical):
            config["fields"][2].update(
                kind=kind, incorporation={"rule_ref": "inc/fecha", "additional_rule": "no_aplica"},
                rule_ref="regla/sintetica", **attributes,
            )
        self.base = AutomaticBase(*sources_with(configure))
        self.review = self.base.apply(self.base.initial("run-sintetico"), Command(
            name, 0, "correct", {"kind": kind, "value": value},
        ), actor="actor-sintetico", now=NOW).review

    def test_date_conversion_and_decimal_equality_follow_field_types(self):
        cases = [
            ("date_dmy", "4/5/2024", "date_dmy", "2024-05-04", "2024-05-04", {}),
            ("date_dmy", "4/5/2024", "date_dmy", "04/05/2024", "2024-05-04", {}),
            ("number", "1.25", "number", "01.2500", "1.25", {"precision": 2}),
        ]
        for kind, reviewed, validation, current, expected, config in cases:
            with self.subTest(kind=kind):
                self.set_scalar_review("fecha_hito", kind, reviewed, **config)
                meta = replace(METADATA, fields=(*METADATA.fields, RemoteField(
                    "fecha_hito", "demo", "text", validation=validation,
                )))
                self.client.metadata = meta
                self.client.row = {"fecha_hito": current}
                outcome = inc.prepare_update(self.source(expected_metadata=meta), self.client)
                self.assertEqual(outcome.state, "sin_cambios")
                self.assertEqual(outcome.diff[0].proposed, expected)
                self.client.row = {"fecha_hito": ""}
                outcome = inc.prepare_update(self.source(expected_metadata=meta), self.client)
                self.assertEqual((outcome.diff[0].kind, outcome.diff[0].proposed), ("relleno", expected))

    def test_documentary_absence_requires_its_own_rule_and_code(self):
        def configure(config, clinical):
            local = config["fields"][0]
            local.update(kind="dropdown", absence_codes=[9], absence={"code": 9, "rule_ref": "ausencia"})
            local["options"]["9"] = "No consta"
            clinical["resultados"][0].update(estado="no_encontrado", menciones=[], motivo="No consta.")
        self.base = AutomaticBase(*sources_with(configure))
        self.review = self.base.apply(self.base.initial("run-sintetico"), Command(
            "material_presente", 0, "accept",
        ), actor="actor-sintetico", now=NOW).review
        metadata = replace(METADATA, fields=(*METADATA.fields, RemoteField(
            "material_presente", "demo", "dropdown", ("0", "1", "9"),
        )))
        self.client.metadata = metadata
        self.client.row = {"material_presente": "0"}
        outcome = inc.prepare_update(self.source(expected_metadata=metadata), self.client)
        entry, = outcome.diff
        self.assertEqual((entry.kind, entry.previous, entry.proposed), ("conflicto", "0", "9"))
        config = self.base.configuration
        del config["fields"][0]["absence"]
        outcome = inc.prepare_update(self.source(expected_metadata=metadata, configuration=config), self.client)
        self.assertEqual((outcome.state, outcome.code), ("bloqueada", "invalid_assignment"))

    def session(self, **source_changes):
        session = inc.UpdateSession(self.client)
        session.publish(self.source(**source_changes))
        return session

    def test_conflict_requires_field_policy_and_exact_confirmation(self):
        self.client.row["usos_material___2"] = "0"
        self.assertEqual(self.session().prepare().preview.code, "overwrite_blocked")
        self.assertEqual(self.client.writes, [])
        session = self.session(overwrite_fields=frozenset({"usos_material___2"}))
        operation = session.prepare()
        self.assertEqual(operation.preview.state, "pendiente_confirmacion")
        rejected = session.confirm(operation.id, operation.version)
        self.assertEqual(rejected.preview.code, "conflict_confirmation_required")
        stale = session.confirm(operation.id, operation.version - 1, conflicts={"usos_material___2"})
        self.assertEqual(stale.preview.code, "confirmation_changed")
        self.assertEqual(self.client.writes, [])
        session.confirm(operation.id, operation.version, conflicts={"usos_material___2"})
        self.assertEqual(self.client.writes, [
            ("write", DESTINATION, CONTEXT, {"usos_material___2": "1", "usos_material___6": "0"}),
        ])

    def test_rereads_equal_entries_and_metadata_before_dispatch(self):
        for changed in ("value", "schema"):
            with self.subTest(changed=changed):
                self.client.metadata = METADATA
                self.client.row = {"usos_material___2": "1", "usos_material___6": ""}
                session = self.session()
                operation = session.prepare()
                if changed == "value":
                    self.client.row["usos_material___2"] = "0"
                else:
                    self.client.metadata = replace(METADATA, identifier="other_id")
                result = session.confirm(operation.id, operation.version)
                self.assertEqual(result.preview.state, "bloqueada")
                self.assertIn(result.preview.code, ("diff_changed", "metadata_changed"))
                self.assertEqual(self.client.writes, [])

    def test_duplicate_confirmation_claims_a_single_dispatch_without_holding_lock_during_read(self):
        session = self.session()
        operation = session.prepare()
        entered, release = Event(), Event()

        def pause():
            entered.set()
            if not release.wait(5):
                raise AssertionError("El segundo hilo quedó bloqueado durante la lectura")

        self.client.before_read = pause
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(session.confirm, operation.id, operation.version)
            try:
                self.assertTrue(entered.wait(2))
                repeated = pool.submit(session.confirm, operation.id, operation.version).result(timeout=2)
                self.assertEqual(repeated.id, operation.id)
                self.assertEqual(self.client.writes, [])
            finally:
                release.set()
            first.result(timeout=2)
        session.confirm(operation.id, operation.version)
        self.assertEqual(len(self.client.writes), 1)
        self.assertEqual(session.prepare().id, operation.id)

    def test_close_revoke_review_or_change_destination_while_reading_prevents_dispatch(self):
        for change in ("close", "review", "destination"):
            with self.subTest(change=change):
                self.client.before_read = None
                session = self.session()
                operation = session.prepare()
                entered, release = Event(), Event()

                def pause():
                    entered.set()
                    if not release.wait(5):
                        raise AssertionError("El segundo hilo quedó bloqueado durante la lectura")

                self.client.before_read = pause
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(session.confirm, operation.id, operation.version)
                    try:
                        self.assertTrue(entered.wait(2))
                        if change == "close":
                            pool.submit(session.close).result(timeout=2)
                        elif change == "review":
                            revised = self.base.apply(self.review, Command("usos_material", 1, "undo"),
                                                      actor="actor-sintetico", now=NOW).review
                            updated = self.source(snapshot=self.base.snapshot_json(revised))
                            pool.submit(session.publish, updated).result(timeout=2)
                        else:
                            updated = self.source(context=RowContext("SYN-002"))
                            pool.submit(session.publish, updated).result(timeout=2)
                    finally:
                        release.set()
                    result = first.result(timeout=2)
                self.assertEqual(result.preview.state, "bloqueada")
                self.assertEqual(self.client.writes, [])

    def test_reads_after_dispatch_and_does_not_treat_ack_as_success(self):
        for apply, target in ((True, "verificada"), (False, "discrepancia")):
            with self.subTest(apply=apply):
                self.client.row = CURRENT.copy()
                self.client.after_write = self.client.row.update if apply else lambda _changes: None
                session = self.session()
                operation = session.prepare()
                result = session.confirm(operation.id, operation.version)
                self.assertEqual(result.preview.state, target)
                self.assertEqual([call[0] for call in self.client.calls[-2:]], ["write", "read"])
                self.assertEqual(session.get(operation.id), result)
                self.assertIsNotNone(result.finished_at)

    def test_definitive_rejection_is_failed_without_exposing_raw_error(self):
        def reject(_changes):
            raise WriteRejected("ficticio-secreto-y-cuerpo")
        self.client.after_write = reject
        session = self.session()
        operation = session.prepare()
        result = session.confirm(operation.id, operation.version)
        self.assertEqual((result.preview.state, result.preview.code), ("fallida", "write_rejected"))
        self.assertNotIn("ficticio-secreto", repr(result))
        self.assertEqual(len(self.client.writes), 1)

    def test_timeout_blocks_other_revision_and_only_reconciles_by_reading(self):
        for apply in (True, False):
            with self.subTest(apply=apply):
                self.client.calls.clear()
                self.client.row = CURRENT.copy()

                def timeout(changes):
                    if apply:
                        self.client.row.update(changes)
                    raise TimeoutError("detalle-remoto-ficticio")

                self.client.after_write = timeout
                session = self.session()
                operation = session.prepare()
                pending = session.confirm(operation.id, operation.version)
                self.assertEqual(pending.preview.state, "resultado_incierto")
                revised = self.base.apply(self.review, Command(
                    "usos_material", 1, "correct",
                    {"kind": "checkbox", "options": {"2": "no", "6": "no", "8": "sin_determinar"}},
                ), actor="actor-sintetico", now=NOW).review
                session.publish(self.source(snapshot=self.base.snapshot_json(revised)))
                self.assertEqual(session.prepare().preview.code, "unresolved_update")
                session.confirm(operation.id, operation.version)
                result = session.reconcile(operation.id)
                self.assertEqual(result.preview.state, "verificada" if apply else "resultado_incierto")
                self.assertEqual(len(self.client.writes), 1)
                self.assertEqual(self.client.calls[-1][0], "read")
                session.close()
                fresh = self.session()
                self.assertEqual(fresh.reconcile(operation.id).preview.code, "operation_unavailable")
                self.assertEqual(len(self.client.writes), 1)
                fresh.prepare()
                self.assertEqual([call[0] for call in self.client.calls[-2:]], ["metadata", "read"])

    def test_failed_post_read_is_reconciled_without_writing(self):
        def write(changes):
            self.client.row.update(changes)
            self.client.read_error = "record_unconfirmed"
        self.client.after_write = write
        session = self.session()
        operation = session.prepare()
        result = session.confirm(operation.id, operation.version)
        self.assertEqual((result.preview.state, result.preview.code), ("resultado_incierto", "verification_unavailable"))
        self.client.read_error = None
        self.client.row["usos_material___6"] = "1"
        result = session.reconcile(operation.id)
        self.assertEqual(result.preview.state, "discrepancia")
        self.assertEqual([(item.column, item.matches) for item in result.observations], [
            ("usos_material___2", True), ("usos_material___6", False),
        ])
        self.assertEqual(len(self.client.writes), 1)

    def test_new_diff_supersedes_old_confirmation_even_if_remote_value_reverts(self):
        session = self.session(overwrite_fields=frozenset({"usos_material___2"}))
        original = session.prepare()
        self.assertEqual(session.prepare(), original)
        self.client.row["usos_material___2"] = "0"
        newer = session.prepare()
        self.assertNotEqual(newer.version, original.version)
        self.client.row["usos_material___2"] = ""
        old = session.confirm(original.id, original.version)
        self.assertEqual((old.preview.state, old.preview.code), ("bloqueada", "preview_superseded"))
        self.assertEqual(self.client.writes, [])
