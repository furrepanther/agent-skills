from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path
from typing import Any

import pytest


SCRIPT = (
    Path(__file__).resolve().parent
    / "../runtime/primus-local-v1/bin/primus-general-code-review"
).resolve()


@lru_cache(maxsize=1)
def targeted_repair_reason():
    source = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "targeted_repair_reason"
    )
    namespace = {
        "Any": Any,
        "REPAIRABLE_OUTPUT_ERROR_PATTERNS": (),
        "REPAIRABLE_INSUFFICIENT_TERMS": (),
        "verified_source_page_scope_only_block": lambda _result, packet: packet.get(
            "verified_scope_only", False
        ),
        "verified_source_page_review_scope": lambda packet: (
            {"verified": True} if packet.get("verified_page_scope", False) else None
        ),
        "pointer_only_evidence_block": lambda _result, _packet: False,
        "packet_evidence_defects": lambda _packet: False,
    }
    module = ast.Module(body=[function], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(SCRIPT), "exec"), namespace)
    return namespace["targeted_repair_reason"]


def review_result(*, decision="insufficient_evidence", status="clear", gaps=None):
    return {
        "merge_decision": {"decision": decision, "reason": "review incomplete"},
        "findings": [],
        "requirements_extracted": [
            {
                "id": "R1",
                "requirement": "The accepted criteria have evidence.",
                "source": "ACCEPTANCE_CRITERIA",
                "status": status,
            }
        ],
        "test_assertion_gaps": list(gaps or []),
    }


@pytest.mark.parametrize("status", ["ambiguous", "missing_evidence"])
def test_unresolved_requirement_status_triggers_bounded_repair(status):
    result = review_result(status=status)

    reason = targeted_repair_reason()(result, "", {}, 0)

    assert reason == "reviewer reported unresolved requirement or test-assertion evidence"


def test_blocking_test_assertion_gap_triggers_bounded_repair():
    result = review_result(
        gaps=[
            {
                "requirement_id": "R1",
                "gap": "No assertion verifies the acceptance criterion.",
                "blocking": True,
            }
        ]
    )

    reason = targeted_repair_reason()(result, "", {}, 0)

    assert reason == "reviewer reported unresolved requirement or test-assertion evidence"


def test_nonblocking_page_scope_gap_alone_does_not_trigger_repair():
    result = review_result(
        gaps=[
            {
                "requirement_id": "R1",
                "gap": "Sibling source pages are delivered in separate requests.",
                "blocking": False,
            }
        ]
    )

    assert targeted_repair_reason()(result, "", {}, 0) == ""


def test_substantive_block_is_not_reclassified_as_repairable():
    result = review_result(decision="block", status="missing_evidence")

    assert targeted_repair_reason()(result, "", {}, 0) == ""


def test_verified_page_scope_only_block_remains_resolved_by_page_contract():
    result = review_result(status="ambiguous")

    assert targeted_repair_reason()(result, "", {"verified_scope_only": True}, 0) == ""


@pytest.mark.parametrize("status", ["ambiguous", "missing_evidence"])
def test_semantic_uncertainty_on_verified_single_page_is_not_retried_as_transport(status):
    result = review_result(status=status)

    assert targeted_repair_reason()(result, "", {"verified_page_scope": True}, 0) == ""
