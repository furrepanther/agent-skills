"""A reviewer's explicit uncertainty or block must never become a clean pass."""

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

fixture_path = Path(__file__).with_name("test_checker_requirement_status_fail_closed.py")
spec = importlib.util.spec_from_file_location("reviewer_decision_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
checker = fixture.checker


def _normalize(decision, findings, source="verified source bytes"):
    model = fixture.policy_result()
    model["merge_decision"] = {
        "decision": decision,
        "reason": "reviewer decision based on the available source",
        "confidence": "medium",
    }
    model["findings"] = copy.deepcopy(findings)
    packet = {
        "TASK": "review the criterion evidence",
        "ACCEPTANCE_CRITERIA": ["the criterion has verified evidence"],
        "DIFF_OR_FILES": source,
        "TESTS": ["T1|assertion=the exact behavior is checked|covers=R1|status=PASS"],
        "KNOWN_CONSTRAINTS": ["preserve the evidence boundary"],
        "PROVENANCE": {
            "repo_or_scope": "fixture", "base_revision": "fixture-revision",
            "provenance_verified": True, "complete_packet": True,
        },
    }
    return checker.coerce_result(
        model, packet=packet, packet_id="fixture", packet_hash="a" * 64,
        route={"model_had_merge_decision": True, "route_evidence_verified": True},
        finish_reason="stop",
    )


@pytest.mark.parametrize("findings", [[], [{
    "severity": "Low", "blocking": False,
    "description": "A separately reviewable edge case remains unclear.",
}]])
def test_explicit_insufficient_evidence_is_never_promoted_to_no_block(findings):
    result = _normalize("insufficient_evidence", findings)
    assert result["merge_decision"]["decision"] == "insufficient_evidence"
    assert result["merge_decision"]["reason"] == "reviewer decision based on the available source"


def test_explicit_block_is_not_downgraded_when_findings_are_nonblocking():
    result = _normalize("block", [{
        "severity": "Low", "blocking": False,
        "description": "A separately reviewable edge case remains unclear.",
    }])
    assert result["merge_decision"]["decision"] == "block"


def test_explicit_no_block_remains_possible_with_complete_evidence():
    result = _normalize("no_blocking_defect_found", [])
    assert result["merge_decision"]["decision"] == "no_blocking_defect_found"


def test_router_context_does_not_discard_independent_review_findings():
    findings = [
        {"severity": "Low", "blocking": False, "description": "First edge case remains unclear."},
        {"severity": "Low", "blocking": False, "description": "Second edge case remains unclear."},
    ]
    result = _normalize(
        "insufficient_evidence", findings,
        "cloud_fallback_required x-inference-cloud-required 127.0.0.1:11888",
    )
    scenarios = {item["failure_scenario"] for item in result["findings"]}
    assert {finding["description"] for finding in findings} <= scenarios


def test_independent_mixed_severity_findings_are_retained():
    findings = [
        {"severity": "High", "blocking": True, "description": "A real failure is unreported."},
        {"severity": "Low", "blocking": False, "description": "A separate edge case is unclear."},
    ]
    result = _normalize("block", findings)
    scenarios = {item["failure_scenario"] for item in result["findings"]}
    assert {finding["description"] for finding in findings} <= scenarios
    assert result["merge_decision"]["decision"] == "block"
