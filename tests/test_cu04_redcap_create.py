"""Alta sintética a partir de decisiones REV, con un doble en el límite remoto."""

import unittest
from dataclasses import replace

from src.cu04 import incorporacion as inc
from src.cu04.redcap import RemoteError, RemoteField
from src.cu04.revision import AutomaticBase, Command
from test_cu04_incorporacion import ClientDouble, CONTEXT, DESTINATION, METADATA
from test_cu04_revision import NOW, sources


class CreationReadDouble(ClientDouble):
    def __init__(self):
        super().__init__()
        self.matches = ()
        self.id_taken = False
        self.metadata = replace(METADATA, fields=(*METADATA.fields, RemoteField("demo_identity", "demo", "text")))

    def lookup_creation(self, destination, policy, identity, record):
        self.calls.append(("lookup", destination, identity, record))
        if self.read_error:
            raise RemoteError(self.read_error)
        return self.matches, self.id_taken


class CreatePreparationTests(unittest.TestCase):
    def setUp(self):
        base = AutomaticBase(*sources())
        initial = base.initial("run-sintetico")
        review = base.apply(initial, Command("usos_material", 0, "accept"), actor="actor-sintetico", now=NOW).review
        self.client = CreationReadDouble()
        self.source_values = dict(
            execution_id=review.execution_id, actor="actor-sintetico",
            snapshot=base.snapshot_json(review), configuration=base.configuration,
            destination=DESTINATION, context=replace(CONTEXT, record="NEW-001"),
            identity_verified=True, authorized=True, expected_metadata=self.client.metadata,
            configuration_ref=base.configuration_ref,
        )
        self.initial = base.snapshot_json(initial)

    def prepare(self, *, auto=False, identity="PERSON-A", minimum=("usos_material___2",), **changes):
        policy = inc.CreationPolicy("demo_identity", r"PERSON-[A-Z]+", None if auto else r"NEW-[0-9]+",
                                    None, frozenset(minimum))
        self.client.metadata = replace(self.client.metadata, auto_number=auto)
        source_values = self.source_values | {"expected_metadata": self.client.metadata} | changes
        return inc.prepare_create(inc.CreateSource(**source_values, policy=policy,
                                                   identity=identity), self.client)

    def test_exact_payload_and_autonumber_omit_unassigned_id(self):
        expected = {"demo_identity": "PERSON-A", "usos_material___2": "1", "usos_material___6": "0"}
        for auto in (False, True):
            with self.subTest(auto=auto):
                preview = self.prepare(auto=auto, context=replace(CONTEXT, record="" if auto else "NEW-001"))
                self.assertEqual(preview.state, "pendiente_confirmacion")
                self.assertEqual(dict(preview.payload), expected if auto else {"demo_id": "NEW-001", **expected})
                self.assertEqual(self.client.calls[-1], ("lookup", DESTINATION, "PERSON-A", None if auto else "NEW-001"))

    def test_incomplete_minimum_invalid_identity_and_review_block(self):
        for inputs, expected in [
            ({"minimum": ("usos_material___8",)}, "creation_minimum_missing"),
            ({"identity": "PERSON-A / PERSON-B"}, "identity_unverified"),
            ({"snapshot": self.initial}, "review_required"),
            ({"authorized": False}, "not_authorized"),
            ({"auto": True}, "invalid_creation_id"),
            ({"context": CONTEXT}, "invalid_creation_id"),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(self.prepare(**inputs).code, expected)
                self.assertFalse(any(call[0] == "lookup" for call in self.client.calls))

    def test_duplicate_ambiguous_conflicting_or_incomplete_lookup_blocks(self):
        for matches, taken, error, code in [
            ((("NEW-002", None),), False, None, "duplicate_identity"),
            ((("NEW-002", None), ("NEW-003", None)), False, None, "ambiguous_identity"),
            ((), True, None, "creation_id_conflict"),
            ((), False, "creation_lookup_inconclusive", "creation_lookup_inconclusive"),
        ]:
            with self.subTest(code=code):
                self.client.matches, self.client.id_taken, self.client.read_error = matches, taken, error
                self.assertEqual(self.prepare().code, code)
