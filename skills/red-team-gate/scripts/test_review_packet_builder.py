#!/usr/bin/env python3
"""Executable regression coverage for the Red-Team-Gate packet builder."""

from __future__ import annotations

import copy
import hashlib
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent))
from review_packet_builder import (  # noqa: E402
    DEFAULT_STORAGE_LIMIT,
    PacketError,
    build_packet,
    canonical_bytes,
    sample_draft,
    sha256_json,
)


class PacketBuilderTests(unittest.TestCase):
    def test_valid_packet_is_attested_and_wire_bounded(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["promotion_intent"] = "no_claim"
        packet = build_packet(draft)
        provenance = packet["PROVENANCE"]
        self.assertTrue(provenance["provenance_verified"])
        self.assertTrue(provenance["complete_packet"])
        self.assertIn("wire_sha256", provenance)
        wire_digest_input = copy.deepcopy(packet)
        wire_digest_input["PROVENANCE"].pop("wire_sha256")
        self.assertEqual(provenance["wire_sha256"], sha256_json(wire_digest_input))
        self.assertTrue(provenance["gate_state"]["no_claim"])
        self.assertEqual(
            packet["EVIDENCE"][0]["provenance"],
            draft["EVIDENCE"][0]["provenance"],
        )
        self.assertEqual(
            provenance["gate_state"]["pointer_cleanup_applicability"],
            "pending_storage_decision",
        )
        self.assertFalse(provenance["cleanup_verified"])

    def test_solid_snake_focus_ranges_are_preserved_and_verified_against_full_source(self) -> None:
        draft = sample_draft()
        path = "runtime.py"
        content = "def authenticate():\n    return 'PurpleCanyon'\n\ndef recover():\n    return True\n"
        draft["DIFF_OR_FILES"] = [{"path": path, "diff": "+" + content}]
        draft["PROVENANCE"]["artifact_refs"] = [path]
        draft["FULL_ARTIFACTS"] = [{
            "path": path,
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode()).hexdigest(),
            "size_bytes": len(content.encode()),
        }]
        draft["SOLID_SNAKE_FOCUS"] = {
            "schema": "red-team-gate-solid-snake-focus-v1",
            "scopes": [{
                "scope_id": "auth-recovery",
                "intent": "Check authentication and recovery call order.",
                "criterion_ids": ["AC-001"],
                "excerpts": [{"path": path, "start_line": 1, "end_line": 5}],
            }],
        }
        packet = build_packet(draft)
        self.assertEqual(packet["SOLID_SNAKE_FOCUS"], draft["SOLID_SNAKE_FOCUS"])
        self.assertRegex(packet["PROVENANCE"]["source_packet_sha256"], r"^[0-9a-f]{64}$")

        invalid = copy.deepcopy(draft)
        invalid["SOLID_SNAKE_FOCUS"]["scopes"][0]["excerpts"][0]["end_line"] = 99
        with self.assertRaisesRegex(PacketError, "range exceeds source file"):
            build_packet(invalid)

    def test_no_claim_does_not_exempt_required_pointer_cleanup(self) -> None:
        draft = sample_draft()
        content = "def semantic_recovery():\n    return True\n"
        draft["DIFF_OR_FILES"] = [{"path": "runtime.py", "diff": "+" + content}]
        draft["PROVENANCE"]["artifact_refs"] = ["runtime.py"]
        draft["PROVENANCE"]["repo_or_scope"] = "memory-fabric-runtime"
        draft["PROVENANCE"]["promotion_intent"] = "no_claim"
        draft["FULL_ARTIFACTS"] = [{
            "path": "runtime.py",
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode()).hexdigest(),
            "size_bytes": len(content.encode()),
        }]
        packet = build_packet(draft)
        provenance = packet["PROVENANCE"]
        self.assertTrue(provenance["pointer_required"])
        self.assertTrue(provenance["gate_state"]["no_claim"])
        self.assertEqual(provenance["gate_state"]["pointer_cleanup_applicability"], "required_before_promotion")
        self.assertFalse(provenance["cleanup_verified"])

    def test_existing_pointer_is_not_exempt_even_if_inline_source_fits(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["promotion_intent"] = "no_claim"
        draft["PROVENANCE"]["temporary_evidence_pointer"] = {"memory_id": "temporary-record"}
        packet = build_packet(draft)
        provenance = packet["PROVENANCE"]
        self.assertFalse(provenance["pointer_verified"])
        self.assertFalse(provenance["cleanup_verified"])
        self.assertEqual(provenance["gate_state"]["pointer_cleanup_applicability"], "required_before_promotion")

    def test_valid_cleanup_proof_sets_builder_attestation(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["cleanup_proof"] = {
            "status": "pass",
            "receipt_ref": "inline:cleanup-receipt",
            "receipt_sha256_full": hashlib.sha256(b"cleanup-receipt").hexdigest(),
            "target": "/tmp/primus-review/exact-temporary-record",
            "observed_absence": [
                "/tmp/primus-review/exact-temporary-record",
                "/tmp/primus-review/exact-temporary-record.pointer",
            ],
            "record_cap": 1,
            "byte_cap": 65536,
            "active_pointer_check": "pass",
            "post_delete_check": "pass",
            "recursive_tree_check": "pass",
            "recursive_tree_entry_count": 0,
        }
        packet = build_packet(draft)
        self.assertTrue(packet["PROVENANCE"]["cleanup_verified"])
        self.assertEqual(packet["PROVENANCE"]["gate_state"]["pointer_cleanup_applicability"], "required_before_promotion")

    def test_cleanup_proof_requires_reviewable_receipt_and_guards(self) -> None:
        draft = sample_draft()
        proof = {
            "status": "pass",
            "receipt_ref": "missing-receipt.json",
            "receipt_sha256_full": hashlib.sha256(b"receipt").hexdigest(),
            "target": "/tmp/primus-review/exact-temporary-record",
            "observed_absence": ["/tmp/primus-review/exact-temporary-record"],
            "record_cap": 1,
            "byte_cap": 1024,
            "active_pointer_check": "pass",
            "post_delete_check": "pass",
            "recursive_tree_check": "pass",
            "recursive_tree_entry_count": 0,
        }
        draft["PROVENANCE"]["cleanup_proof"] = proof
        with self.assertRaises(PacketError):
            build_packet(draft)

        proof["receipt_ref"] = "inline:receipt"
        proof["active_pointer_check"] = "fail"
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_unknown_evidence_forces_no_claim(self) -> None:
        draft = sample_draft()
        draft["EVIDENCE"][0]["status"] = "unknown"
        draft["EVIDENCE"][0]["blocker"] = "independent runtime evidence is pending"
        draft["EVIDENCE"][0]["no_claim"] = True
        packet = build_packet(draft)
        self.assertTrue(packet["PROVENANCE"]["gate_state"]["no_claim"])
        self.assertEqual(packet["PROVENANCE"]["gate_state"]["promotion_decision"], "no_claim")

    def test_unknown_evidence_without_blocker_or_no_claim_is_rejected(self) -> None:
        draft = sample_draft()
        draft["EVIDENCE"][0]["status"] = "unknown"
        with self.assertRaises(PacketError):
            build_packet(draft)
        draft["EVIDENCE"][0]["blocker"] = "independent runtime evidence is pending"
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_evidence_artifact_reference_must_be_exact_or_inline(self) -> None:
        draft = sample_draft()
        draft["EVIDENCE"][0]["artifact_ref"] = "missing-artifact.json"
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_unknown_evidence_fields_are_rejected(self) -> None:
        draft = sample_draft()
        draft["EVIDENCE"][0]["typo_field"] = "not accepted"
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_evidence_requires_typed_bounded_provenance(self) -> None:
        invalid_evidence = []

        missing = sample_draft()
        del missing["EVIDENCE"][0]["provenance"]
        invalid_evidence.append(missing)

        invalid_cap = sample_draft()
        invalid_cap["EVIDENCE"][0]["provenance"]["byte_cap"] = True
        invalid_evidence.append(invalid_cap)

        zero_byte_cap = sample_draft()
        zero_byte_cap["EVIDENCE"][0]["provenance"]["byte_cap"] = 0
        invalid_evidence.append(zero_byte_cap)

        zero_line_cap = sample_draft()
        zero_line_cap["EVIDENCE"][0]["provenance"]["line_cap"] = 0
        invalid_evidence.append(zero_line_cap)

        negative_byte_cap = sample_draft()
        negative_byte_cap["EVIDENCE"][0]["provenance"]["byte_cap"] = -1
        invalid_evidence.append(negative_byte_cap)

        negative_line_cap = sample_draft()
        negative_line_cap["EVIDENCE"][0]["provenance"]["line_cap"] = -1
        invalid_evidence.append(negative_line_cap)

        non_integer_byte_cap = sample_draft()
        non_integer_byte_cap["EVIDENCE"][0]["provenance"]["byte_cap"] = 1.5
        invalid_evidence.append(non_integer_byte_cap)

        non_integer_line_cap = sample_draft()
        non_integer_line_cap["EVIDENCE"][0]["provenance"]["line_cap"] = 1.5
        invalid_evidence.append(non_integer_line_cap)

        oversized_byte_cap = sample_draft()
        oversized_byte_cap["EVIDENCE"][0]["provenance"]["byte_cap"] = 65537
        invalid_evidence.append(oversized_byte_cap)

        oversized_line_cap = sample_draft()
        oversized_line_cap["EVIDENCE"][0]["provenance"]["line_cap"] = 201
        invalid_evidence.append(oversized_line_cap)

        invalid_timestamp = sample_draft()
        invalid_timestamp["EVIDENCE"][0]["provenance"]["observed_at_utc"] = "2026-01-01T00:00:00"
        invalid_evidence.append(invalid_timestamp)

        invalid_digest = sample_draft()
        invalid_digest["EVIDENCE"][0]["provenance"]["digest"] = "sha256:unknown"
        invalid_evidence.append(invalid_digest)

        unknown_provenance_field = sample_draft()
        unknown_provenance_field["EVIDENCE"][0]["provenance"]["line_limit"] = 20
        invalid_evidence.append(unknown_provenance_field)

        for draft in invalid_evidence:
            with self.subTest(provenance=draft["EVIDENCE"][0].get("provenance")), self.assertRaises(PacketError):
                build_packet(draft)

    def test_evidence_provenance_accepts_exact_cap_maxima(self) -> None:
        draft = sample_draft()
        provenance = draft["EVIDENCE"][0]["provenance"]
        provenance["byte_cap"] = 65536
        provenance["line_cap"] = 200
        packet = build_packet(draft)
        self.assertEqual(packet["EVIDENCE"][0]["provenance"]["byte_cap"], 65536)
        self.assertEqual(packet["EVIDENCE"][0]["provenance"]["line_cap"], 200)

    def test_evidence_cap_errors_explain_positive_integer_maximum(self) -> None:
        cases = (("byte_cap", 0, 65536), ("line_cap", 201, 200))
        for field, invalid_value, maximum in cases:
            with self.subTest(field=field):
                draft = sample_draft()
                draft["EVIDENCE"][0]["provenance"][field] = invalid_value
                with self.assertRaises(PacketError) as context:
                    build_packet(draft)
                self.assertIn(
                    f"EVIDENCE[0].provenance.{field} must be a positive integer no greater than {maximum}",
                    str(context.exception),
                )

    def test_required_text_fields_reject_wrong_types(self) -> None:
        for field in ("TASK", "TESTS", "KNOWN_CONSTRAINTS", "OUT_OF_SCOPE"):
            draft = sample_draft()
            draft[field] = {"unexpected": "object"}
            with self.subTest(field=field):
                with self.assertRaises(PacketError):
                    build_packet(draft)

        draft = sample_draft()
        draft["TESTS"] = ["valid", 7]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_test_assertions_require_stable_ids_coverage_and_status(self) -> None:
        invalid_ledgers = [
            ["pytest -q -> 20 passed"],
            [
                "T1|assertion=first|covers=AC-001|status=PASS",
                "T1|assertion=second|covers=AC-002|status=PASS",
            ],
            ["T1|assertion=unknown criterion|covers=AC-003|status=PASS"],
            ["T1|assertion=bad status|covers=AC-001,AC-002|status=PASSING"],
            ["T1|assertion=only first criterion|covers=AC-001|status=PASS"],
        ]
        for ledger in invalid_ledgers:
            draft = sample_draft()
            draft["TESTS"] = ledger
            with self.subTest(ledger=ledger), self.assertRaises(PacketError):
                build_packet(draft)

        valid = sample_draft()
        packet = build_packet(valid)
        self.assertEqual(packet["TESTS"], valid["TESTS"])

    def test_explicit_criterion_ids_are_canonical_and_coverage_matches_exact_ids(self) -> None:
        draft = sample_draft()
        draft["ACCEPTANCE_CRITERIA"] = [
            {"criterion_id": "ac-101", "text": "first named criterion"},
            {"id": "r22", "description": "second named criterion"},
        ]
        draft["EVIDENCE"][0]["criterion_id"] = "AC-101"
        draft["EVIDENCE"][1]["criterion_id"] = "R22"
        draft["TESTS"] = [
            "T1|assertion=First criterion is checked|covers=AC-101|status=PASS",
            "T2|assertion=Second criterion is checked|covers=R22|status=PASS",
        ]
        packet = build_packet(draft)
        self.assertEqual(
            packet["PROVENANCE"]["gate_state"]["criterion_ids"],
            ["AC-101", "R22"],
        )

        draft["TESTS"][0] = (
            "T1|assertion=First criterion is checked|covers=AC-001|status=PASS"
        )
        with self.assertRaises(PacketError):
            build_packet(draft)

        draft = sample_draft()
        draft["ACCEPTANCE_CRITERIA"] = [
            {"criterion_id": "BASE-GRID-10", "text": "unsupported identifier form"}
        ]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_provenance_identity_and_artifact_refs_reject_coercion(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["base_revision"] = 123
        with self.assertRaises(PacketError):
            build_packet(draft)

        draft = sample_draft()
        draft["PROVENANCE"]["artifact_refs"] = [123]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_forced_attestation_is_rejected(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["complete_packet"] = True
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_missing_criterion_coverage_is_rejected(self) -> None:
        draft = sample_draft()
        draft["EVIDENCE"] = draft["EVIDENCE"][:1]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_duplicate_ids_and_paths_are_rejected(self) -> None:
        duplicate_id = sample_draft()
        duplicate_id["EVIDENCE"][1]["id"] = duplicate_id["EVIDENCE"][0]["id"]
        with self.assertRaises(PacketError):
            build_packet(duplicate_id)
        duplicate_path = sample_draft()
        duplicate_path["DIFF_OR_FILES"].append(copy.deepcopy(duplicate_path["DIFF_OR_FILES"][0]))
        with self.assertRaises(PacketError):
            build_packet(duplicate_path)

    def test_diff_paths_must_be_declared_in_provenance(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["artifact_refs"] = []
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_inline_diff_requires_reviewable_payload(self) -> None:
        draft = sample_draft()
        draft["DIFF_OR_FILES"] = ["skill.md"]
        with self.assertRaises(PacketError):
            build_packet(draft)
        draft["DIFF_OR_FILES"] = [{"path": "skill.md"}]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_full_artifacts_support_path_only_pointer_backing(self) -> None:
        draft = sample_draft()
        draft["DIFF_OR_FILES"] = ["skill.md"]
        content = "actual"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": digest,
            "size_bytes": len(content.encode("utf-8")),
        }]
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]
        packet = build_packet(draft, wire_limit=1000, storage_limit=12000)
        self.assertEqual(packet["DIFF_OR_FILES"], ["skill.md"])
        self.assertEqual(packet["FULL_ARTIFACTS"][0]["content"], content)
        self.assertTrue(packet["PROVENANCE"]["pointer_required"])
        self.assertEqual(packet["PROVENANCE"]["wire_size_status"], "pointer_required")

        mismatched = copy.deepcopy(draft)
        mismatched["DIFF_OR_FILES"] = ["other.md"]
        mismatched["PROVENANCE"]["artifact_refs"] = ["other.md"]
        with self.assertRaisesRegex(PacketError, "exactly match FULL_ARTIFACTS paths"):
            build_packet(mismatched)

    def test_full_artifacts_with_inline_source_still_match(self) -> None:
        draft = sample_draft()
        content = "actual"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        artifact = {
            "path": "skill.md",
            "content": content,
            "file_sha256_full": digest,
            "size_bytes": len(content.encode("utf-8")),
        }
        draft["FULL_ARTIFACTS"] = [artifact]
        draft["SOURCE_ARTIFACTS"] = [copy.deepcopy(artifact)]
        packet = build_packet(draft)
        self.assertEqual(
            packet["DIFF_OR_FILES"], [{"path": "skill.md", "diff": "test"}]
        )
        self.assertTrue(
            packet["PROVENANCE"]["source_delivery"]["inline_bytes_in_lane"]
        )

    def test_full_artifacts_require_complete_content(self) -> None:
        draft = sample_draft()
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "file_sha256_full": hashlib.sha256(b"actual").hexdigest(),
            "size_bytes": 6,
        }]
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_empty_artifact_reference_is_rejected(self) -> None:
        draft = sample_draft()
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md", ""]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_alias_only_input_is_rejected(self) -> None:
        draft = sample_draft()
        draft["implementation_scope"] = draft.pop("DIFF_OR_FILES")
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_digest_and_size_mismatch_are_rejected(self) -> None:
        draft = sample_draft()
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": "actual",
            "file_sha256_full": "0" * 64,
            "size_bytes": 6,
        }]
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_wire_overflow_is_rejected_before_dispatch(self) -> None:
        draft = sample_draft()
        draft["TASK"] = "x" * 5000
        with self.assertRaises(PacketError):
            build_packet(draft, wire_limit=1000)

    def test_full_artifacts_require_pointer_backed_transport(self) -> None:
        draft = sample_draft()
        content = "x" * 3000
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "size_bytes": len(content.encode("utf-8")),
        }]
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]
        packet = build_packet(draft, wire_limit=1000, storage_limit=12000)
        self.assertTrue(packet["PROVENANCE"]["pointer_required"])
        self.assertEqual(packet["PROVENANCE"]["wire_size_status"], "pointer_required")

    def test_large_complete_source_uses_bounded_chunk_transport_capacity(self) -> None:
        draft = sample_draft()
        content = "source-line\n" * 12_000
        draft["DIFF_OR_FILES"] = ["skill.md"]
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "size_bytes": len(content.encode("utf-8")),
        }]
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]

        packet = build_packet(draft)
        serialized_size = len(canonical_bytes(packet))

        self.assertGreater(serialized_size, 120_000)
        self.assertLessEqual(serialized_size, DEFAULT_STORAGE_LIMIT)
        self.assertTrue(packet["PROVENANCE"]["pointer_required"])
        self.assertEqual(packet["FULL_ARTIFACTS"][0]["content"], content)

    def test_pointer_backed_packet_fails_before_exceeding_explicit_storage_cap(self) -> None:
        draft = sample_draft()
        content = "x" * 20_000
        draft["DIFF_OR_FILES"] = ["skill.md"]
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "size_bytes": len(content.encode("utf-8")),
        }]
        draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]

        with self.assertRaisesRegex(PacketError, "serialized storage packet"):
            build_packet(draft, wire_limit=1000, storage_limit=12_000)

    def test_source_artifacts_emit_verified_inline_delivery(self) -> None:
        draft = sample_draft()
        content = "source = 'complete'\n"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        draft["SOURCE_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": digest,
        }]

        packet = build_packet(draft)

        source = packet["SOURCE_ARTIFACTS"][0]
        delivery = packet["PROVENANCE"]["source_delivery"]
        self.assertEqual(source["content"], content)
        self.assertEqual(source["file_sha256_full"], digest)
        self.assertEqual(source["size_bytes"], len(content.encode("utf-8")))
        self.assertEqual(delivery["transport"], "inline_complete_bytes")
        self.assertTrue(delivery["complete_bytes_stored"])
        self.assertTrue(delivery["inline_bytes_in_lane"])
        self.assertEqual(delivery["artifact_refs"], ["skill.md"])
        self.assertEqual(delivery["file_sha256_full"], [digest])
        self.assertFalse(packet["PROVENANCE"]["pointer_required"])

    def test_explicit_pointer_requirement_wins_over_inline_source(self) -> None:
        draft = sample_draft()
        content = "source"
        draft["SOURCE_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        }]
        draft["PROVENANCE"]["require_temporary_evidence_pointer"] = True

        packet = build_packet(draft)

        self.assertTrue(packet["PROVENANCE"]["pointer_required"])

    def test_source_artifacts_reject_bad_digest_coverage_and_forged_delivery(self) -> None:
        content = "source"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()

        bad_digest = sample_draft()
        bad_digest["SOURCE_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": content,
            "file_sha256_full": "0" * 64,
        }]
        with self.assertRaises(PacketError):
            build_packet(bad_digest)

        wrong_path = sample_draft()
        wrong_path["SOURCE_ARTIFACTS"] = [{
            "path": "other.md",
            "content": content,
            "file_sha256_full": digest,
        }]
        with self.assertRaises(PacketError):
            build_packet(wrong_path)

        forged = sample_draft()
        forged["PROVENANCE"]["source_delivery"] = {
            "transport": "inline_complete_bytes",
            "complete_bytes_stored": True,
            "inline_bytes_in_lane": True,
        }
        with self.assertRaises(PacketError):
            build_packet(forged)

    def test_source_artifacts_must_match_full_artifacts(self) -> None:
        draft = sample_draft()
        full_content = "full source"
        source_content = "different source"
        draft["FULL_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": full_content,
            "file_sha256_full": hashlib.sha256(full_content.encode("utf-8")).hexdigest(),
        }]
        draft["SOURCE_ARTIFACTS"] = [{
            "path": "skill.md",
            "content": source_content,
            "file_sha256_full": hashlib.sha256(source_content.encode("utf-8")).hexdigest(),
        }]
        with self.assertRaises(PacketError):
            build_packet(draft)

    def test_invalid_drafts_make_zero_downstream_calls(self) -> None:
        downstream_calls = []

        def dispatch(draft):
            packet = build_packet(draft)
            downstream_calls.append(packet)
            return packet

        invalid = sample_draft()
        invalid["PROVENANCE"]["complete_packet"] = True
        with self.assertRaises(PacketError):
            dispatch(invalid)
        invalid = sample_draft()
        invalid["EVIDENCE"] = invalid["EVIDENCE"][:1]
        with self.assertRaises(PacketError):
            dispatch(invalid)
        invalid = sample_draft()
        invalid["TASK"] = "x" * 20000
        with self.assertRaises(PacketError):
            dispatch(invalid)
        invalid = sample_draft()
        invalid["TESTS"] = {"not": "a list"}
        with self.assertRaises(PacketError):
            dispatch(invalid)
        self.assertEqual(downstream_calls, [])


if __name__ == "__main__":
    unittest.main()
