"""Envío, verificación y reconciliación con el transporte de ensayo."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import redcap_synthetic_server as synthetic

from src.cu04 import incorporacion as inc
from src.cu04.redcap import RowContext, SyntheticRedcapAdapter
from src.cu04.revision import AutomaticBase, Command
from test_cu04_revision import NOW, sources


class CreateDispatchTests(unittest.TestCase):
    def setup_creation(self, *, auto=False, identity="PERSON-A", record=None):
        self.transport = synthetic.RedcapTransport()
        self.transport.creation_auto = auto
        self.client = SyntheticRedcapAdapter(self.transport)
        base = AutomaticBase(*sources())
        review = base.apply(base.initial("run-sintetico"), Command("usos_material", 0, "accept"),
                            actor="actor-sintetico", now=NOW).review
        self.source_values = dict(
            execution_id=review.execution_id, actor="actor-sintetico",
            snapshot=base.snapshot_json(review), configuration=base.configuration,
            destination=synthetic.DESTINATION, context=RowContext(record if record is not None else
                                                                 ("" if auto else "NEW-001"), synthetic.EVENT),
            identity_verified=True, authorized=True, expected_metadata=self.client.read_metadata(synthetic.DESTINATION),
            configuration_ref=base.configuration_ref, policy=synthetic.creation_policy(auto), identity=identity,
        )
        self.session = self.new_session()
        return self.session.prepare()

    def new_session(self, **source_changes):
        session = inc.UpdateSession(self.client)
        session.publish(inc.CreateSource(**(self.source_values | source_changes)))
        return session

    def test_create_once_and_read_values_with_both_id_strategies(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                operation = self.setup_creation(auto=auto)
                self.assertEqual(operation.preview.state, "pendiente_confirmacion")
                result = self.session.confirm(operation.id, operation.version)
                self.assertEqual((result.preview.state, result.record_id), ("verificada", "1" if auto else "NEW-001"))
                self.assertEqual({item.column: item.value for item in result.observations},
                                 {"demo_identity": "PERSON-A", "usos_material___2": "1", "usos_material___6": "0"})
                record, values = self.transport.creations[0]
                self.assertEqual(record, result.record_id)
                self.assertEqual(values, dict(operation.preview.payload))
                self.assertEqual(self.session.confirm(operation.id, operation.version), result)
                self.assertEqual(self.new_session().prepare().preview.code, "duplicate_identity")
                self.assertEqual(len(self.transport.creations), 1)
                self.assertEqual(self.transport.writes, [])

    def test_remote_change_and_stale_review_block_without_creating(self):
        operation = self.setup_creation()
        self.transport.rows["SYN-002"]["demo_identity"] = "PERSON-A"
        self.assertEqual(self.session.confirm(operation.id, operation.version).preview.code, "duplicate_identity")
        del self.transport.rows["SYN-002"]["demo_identity"]
        operation = self.session.prepare()
        source = inc.CreateSource(**self.source_values)
        self.session.publish(replace(source, snapshot={**source.snapshot, "version": 2}))
        self.assertEqual(self.session.confirm(operation.id, operation.version).preview.code, "source_changed")
        self.assertEqual(self.transport.creations, [])

    def test_changed_metadata_blocks_confirmation(self):
        operation = self.setup_creation()
        self.transport.creation_auto = True
        result = self.session.confirm(operation.id, operation.version)
        self.assertEqual((result.preview.state, result.preview.code), ("bloqueada", "metadata_changed"))
        self.assertEqual(self.transport.create_requests, 0)

    def test_acknowledgement_with_different_values_is_not_verified(self):
        operation = self.setup_creation()
        self.transport.before_read = lambda: self.transport.rows["NEW-001"].update(usos_material___2="0")
        result = self.session.confirm(operation.id, operation.version)
        self.assertEqual((result.preview.state, result.record_id), ("discrepancia", "NEW-001"))
        self.assertEqual({item.column for item in result.observations if item.matches is False}, {"usos_material___2"})
        self.assertEqual(self.transport.create_requests, 1)
        self.assertEqual(self.new_session().prepare().preview.code, "duplicate_identity")

    def test_timeout_and_unknown_id_reconcile_by_read_without_retry(self):
        for failure, expected, duplicate in [
            ("timeout_before", "resultado_incierto", "creation_lookup_inconclusive"),
            ("timeout_after", "verificada", "duplicate_identity"),
            ("unknown_id", "verificada", "duplicate_identity"),
        ]:
            with self.subTest(failure=failure):
                operation = self.setup_creation(auto=True)
                self.transport.creation_failure = failure
                uncertain = self.session.confirm(operation.id, operation.version)
                self.assertEqual((uncertain.preview.state, uncertain.record_id), ("resultado_incierto", None))
                self.assertEqual(self.session.prepare().preview.code, "unresolved_creation")
                self.assertEqual(self.new_session().prepare().preview.code, duplicate)
                result = self.session.reconcile(operation.id)
                self.assertEqual((result.preview.state, result.record_id),
                                 (expected, "1" if expected == "verificada" else None))
                self.assertEqual(self.transport.create_requests, 1)
                self.assertEqual(len(self.transport.creations), int(failure != "timeout_before"))

    def test_lost_response_does_not_claim_record_from_another_attempt(self):
        operation = self.setup_creation(auto=True)
        self.transport.creation_failure = "timeout_after"
        self.session.confirm(operation.id, operation.version)
        self.transport.creation_refs.clear()
        result = self.session.reconcile(operation.id)
        self.assertEqual((result.preview.state, result.record_id), ("resultado_incierto", None))
        self.assertEqual(self.transport.create_requests, 1)

    def test_admission_race_is_checked_atomically_at_destination(self):
        first = self.setup_creation(auto=True)
        second_session = self.new_session()
        second = second_session.prepare()
        entered, release = Event(), Event()

        def wait_before_create():
            entered.set()
            if not release.wait(5):
                raise AssertionError("El envío no se desbloqueó")

        self.transport.before_create = wait_before_create
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(self.session.confirm, first.id, first.version)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.session.confirm(first.id, first.version).preview.state,
                                 "enviada_pendiente_verificacion")
                self.transport.before_create = None
                self.assertEqual(second_session.confirm(second.id, second.version).preview.state, "verificada")
            finally:
                release.set()
            self.assertEqual(task.result().preview.state, "fallida")
        self.assertEqual(len(self.transport.creations), 1)
