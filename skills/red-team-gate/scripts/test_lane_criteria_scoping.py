#!/usr/bin/env python3
"""Regression coverage for lane-local acceptance-criterion scoping."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = SKILL_ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME_ROOT / "lib"))
ENTRYPOINT = RUNTIME_ROOT / "bin" / "primus-general-code-review"
LOADER = importlib.machinery.SourceFileLoader("primus_general_code_review_lane_scope_test", str(ENTRYPOINT))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load Red-Team Gate review wrapper")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = MODULE
SPEC.loader.exec_module(MODULE)


def main() -> int:
    packet = {
        "ACCEPTANCE_CRITERIA": [
            {"criterion_id": "AC-005", "text": "release pin is exact"},
            {
                "criterion_id": "AC-006",
                "text": "The Grumpy lane uses the authorized local router and attests its route receipt.",
            },
        ],
        "EVIDENCE": [
            {"criterion_id": "AC-005", "status": "PASS"},
            {"criterion_id": "AC-006", "status": "PASS"},
        ],
        "TESTS": [
            "T6|assertion=release pin matches|covers=AC-005|status=PASS",
            "T7|assertion=local Grumpy route is attested|covers=AC-006|status=PASS",
            {"id": "T8", "assertion": "router proof", "covers": ["AC-006"]},
        ],
    }

    lane_packet = MODULE._scope_lane_acceptance_criteria(packet)
    assert [row["criterion_id"] for row in lane_packet["ACCEPTANCE_CRITERIA"]] == ["AC-005"]
    assert lane_packet["EVIDENCE"] == [{"criterion_id": "AC-005", "status": "PASS"}]
    assert lane_packet["TESTS"] == [
        "T6|assertion=release pin matches|covers=AC-005|status=PASS"
    ]
    # Scoping must use a copy: the authoritative snapshot for Grumpy retains
    # every criterion, evidence row, and test row.
    assert len(packet["ACCEPTANCE_CRITERIA"]) == 2
    assert len(packet["EVIDENCE"]) == 2
    assert len(packet["TESTS"]) == 3

    unrelated_ac006 = {
        "ACCEPTANCE_CRITERIA": [
            {"criterion_id": "AC-006", "text": "The release manifest and startup pin match the source closure."},
        ],
        "EVIDENCE": [{"criterion_id": "AC-006", "status": "PASS"}],
        "TESTS": ["T6|assertion=release pin matches|covers=AC-006|status=PASS"],
    }
    preserved = MODULE._scope_lane_acceptance_criteria(unrelated_ac006)
    assert preserved == unrelated_ac006

    nonstandard_id_route = {
        "ACCEPTANCE_CRITERIA": [
            {"criterion_id": "AC-019", "text": "The Grumpy lane uses the authorized local router and attests its route receipt."},
        ],
        "EVIDENCE": [{"criterion_id": "AC-019", "status": "PASS"}],
        "TESTS": ["T19|assertion=local Grumpy route is attested|covers=AC-019|status=PASS"],
    }
    scoped_route = MODULE._scope_lane_acceptance_criteria(nonstandard_id_route)
    assert scoped_route["ACCEPTANCE_CRITERIA"] == []
    assert scoped_route["EVIDENCE"] == []
    assert scoped_route["TESTS"] == []

    print("lane-criteria-scoping: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
