#!/usr/bin/env python3
"""Evidence transport must preserve criterion proof or fail closed."""

from __future__ import annotations

import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-general-code-review"
loader = SourceFileLoader("evidence_ledger_integrity_review", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
REVIEW = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = REVIEW
spec.loader.exec_module(REVIEW)


def test_compaction_preserves_every_evidence_boundary_and_outcome() -> None:
    rows = [
        {
            "id": f"E-{index:03d}",
            "criterion_id": f"AC-{index:03d}",
            "status": "pass",
            "test_or_locus": f"Focused regression test {index} at src/module_{index}.py",
            "input_boundary": f"A controlled case-{index} request with the peer unavailable and no cloud route",
            "observed_outcome": (
                f"The operation returned the expected typed failure for case {index}; "
                "it retained the original request id, wrote no success receipt, and exposed the recovery action."
            ),
            "artifact_ref": f"tests/evidence_{index}.json",
            "provenance": {
                "source": f"tests/evidence_{index}.json",
                "selector": "complete test result bytes",
                "byte_cap": 4096,
                "digest": f"{index:064x}",
            },
        }
        for index in range(1, 6)
    ]

    compacted = REVIEW.compact_evidence_ledger(rows, 12000)

    assert len(json.dumps(compacted, ensure_ascii=True, sort_keys=True, separators=(",", ":"))) <= 12000
    assert compacted == rows
    for original, delivered in zip(rows, compacted, strict=True):
        assert delivered["criterion_id"] == original["criterion_id"]
        assert delivered["test_or_locus"] == original["test_or_locus"]
        assert delivered["input_boundary"] == original["input_boundary"]
        assert delivered["observed_outcome"] == original["observed_outcome"]
        assert delivered["artifact_ref"] == original["artifact_ref"]
        assert delivered["provenance"] == original["provenance"]


def _long_evidence_rows() -> list[dict[str, str]]:
    return [
        {
            "id": f"E-{index:03d}",
            "criterion_id": f"AC-{index:03d}",
            "status": "pass",
            "test_or_locus": f"Focused regression test {index} at src/module_{index}.py",
            "input_boundary": f"A controlled case-{index} request with the peer unavailable and no cloud route",
            "observed_outcome": (
                f"The operation returned the expected typed failure for case {index}; "
                "it retained the original request id, wrote no success receipt, and exposed the recovery action."
            ),
            "artifact_ref": f"tests/evidence_{index}.json",
        }
        for index in range(1, 6)
    ]


def test_lane_packet_uses_lane_budget_and_preserves_full_evidence() -> None:
    draft = {
        "TASK": "Verify evidence-ledger transport preserves complete reviewer evidence.",
        "ACCEPTANCE_CRITERIA": [f"Preserve evidence row {index} exactly." for index in range(1, 6)],
        "DIFF_OR_FILES": [{"path": "src/example.py", "diff": "BEGIN_SOURCE\nreturn True\nEND_SOURCE"}],
        "TESTS": [
            f"T{index}|assertion=Evidence row {index} remains complete|covers=AC-{index:03d}|status=PASS"
            for index in range(1, 6)
        ],
        "KNOWN_CONSTRAINTS": ["Use the configured lane budget."],
        "OUT_OF_SCOPE": ["Production deployment."],
        "PROVENANCE": {
            "repo_or_scope": "red-team-gate evidence transport",
            "base_revision": "test-revision",
            "provenance_verified": True,
            "complete_packet": True,
            "artifact_refs": ["src/example.py"],
        },
    }
    draft["EVIDENCE"] = _long_evidence_rows()
    packet = REVIEW.compact_single_lane_packet(draft, 12000, lane_id="evidence_integrity_test")

    assert packet["EVIDENCE"] == draft["EVIDENCE"]
    for original, delivered in zip(draft["EVIDENCE"], packet["EVIDENCE"], strict=True):
        assert delivered["input_boundary"] == original["input_boundary"]
        assert delivered["observed_outcome"] == original["observed_outcome"]


def test_oversized_evidence_fails_closed_without_shortening_or_dropping_fields() -> None:
    row = {
        "id": "E-oversized",
        "criterion_id": "AC-oversized",
        "status": "pass",
        "test_or_locus": "focused regression test",
        "input_boundary": "controlled input",
        "observed_outcome": "complete outcome that must never be silently shortened",
        "artifact_ref": "tests/full-evidence.json",
    }

    try:
        REVIEW.compact_evidence_ledger([row], 80)
    except ValueError as exc:
        assert "refusing to truncate or omit evidence" in str(exc)
    else:
        raise AssertionError("oversized evidence was silently truncated or omitted")


def test_non_scalar_evidence_fields_fail_closed() -> None:
    row = {
        "id": "E-invalid",
        "criterion_id": "AC-invalid",
        "status": "pass",
        "observed_outcome": ["nested", "untyped", "evidence"],
    }
    try:
        REVIEW.compact_evidence_ledger([row], 1600)
    except ValueError as exc:
        assert "must be a scalar value" in str(exc)
    else:
        raise AssertionError("untyped nested evidence was accepted")


def test_unknown_evidence_fields_fail_closed_instead_of_being_dropped() -> None:
    row = {
        "id": "E-unknown",
        "criterion_id": "AC-unknown",
        "status": "pass",
        "observed_outcome": "complete outcome",
        "reviewer_visible_digest": "a" * 64,
    }
    try:
        REVIEW.compact_evidence_ledger([row], 1600)
    except ValueError as exc:
        assert "refusing to drop them" in str(exc)
    else:
        raise AssertionError("unknown evidence field was silently omitted")


if __name__ == "__main__":
    test_compaction_preserves_every_evidence_boundary_and_outcome()
    test_oversized_evidence_fails_closed_without_shortening_or_dropping_fields()
    test_lane_packet_uses_lane_budget_and_preserves_full_evidence()
    test_non_scalar_evidence_fields_fail_closed()
    test_unknown_evidence_fields_fail_closed_instead_of_being_dropped()
    print("evidence-ledger-integrity: pass")
