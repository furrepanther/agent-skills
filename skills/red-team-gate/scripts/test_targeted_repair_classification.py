"""Do not retry substantive review findings as packet transport defects."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest


SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = SKILL_ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME_ROOT / "lib"))
LOADER = importlib.machinery.SourceFileLoader(
    "primus_general_code_review_targeted_repair_test",
    str(RUNTIME_ROOT / "bin" / "primus-general-code-review"),
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = MODULE
SPEC.loader.exec_module(MODULE)


def _packet() -> dict:
    return {
        "TASK": "Review the scheduler",
        "ACCEPTANCE_CRITERIA": ["Failures are visible"],
        "DIFF_OR_FILES": [{"path": "scheduler.py", "diff": "+ return result"}],
        "TESTS": ["T1|assertion=failure is visible|covers=AC-001|status=PASS"],
        "PROVENANCE": {"provenance_verified": True, "complete_packet": True},
    }


@pytest.mark.parametrize(
    "evidence",
    [
        "Test asserts dict is empty after log failure.",
        "The implementation is missing a test for a failed log write.",
        "An incomplete transaction may leave the worker running.",
    ],
)
def test_substantive_findings_do_not_trigger_packet_repair(evidence):
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "unresolved test gap"},
        "findings": [{"location": "tests/test_scheduler.py", "observed_evidence": evidence}],
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0) == ""


@pytest.mark.parametrize(
    "reason",
    [
        "The review packet is empty.",
        "Required packet sections missing: DIFF_OR_FILES.",
        "The source bytes were not supplied to the reviewer.",
    ],
)
def test_explicit_packet_delivery_complaints_remain_repairable(reason):
    result = {"merge_decision": {"decision": "insufficient_evidence", "reason": reason}}
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0)


def test_actual_missing_packet_field_remains_repairable():
    packet = _packet()
    packet["TESTS"] = []
    result = {"merge_decision": {"decision": "insufficient_evidence", "reason": "missing evidence"}}
    assert MODULE.targeted_repair_reason(result, "", packet, 0)


def test_application_packet_finding_is_not_a_review_packet_defect():
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "packet is empty"},
        "findings": [{"location": "protocol.py:packet", "observed_evidence": "packet is empty"}],
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0) == ""


@pytest.mark.parametrize("location", ["packet.py", "packet.py:128", "review_packet.py", "SOURCE_PAGES.py"])
def test_application_file_with_packet_name_cannot_trigger_transport_retry(location):
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "source bytes are missing"},
        "findings": [{
            "location": location,
            "observed_evidence": "source bytes are missing from the encoded message",
            "required_fix": "preserve source bytes in the application message",
        }],
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0) == ""


@pytest.mark.parametrize("field", MODULE.CHECKER_PACKET_KEYS)
def test_each_normalized_packet_field_has_a_precise_review_location(field):
    assert MODULE.PACKET_FINDING_LOCATION.fullmatch(field)
    assert MODULE.PACKET_FINDING_LOCATION.fullmatch("review_packet."+field)
    assert not MODULE.PACKET_FINDING_LOCATION.fullmatch(field+".py")


def test_finding_targeting_review_packet_can_report_missing_source():
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "source unavailable"},
        "findings": [{"location": "review_packet", "observed_evidence": "source bytes are missing"}],
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0)


def test_mixed_packet_and_code_findings_are_not_discarded_by_retry():
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "The review packet is empty."},
        "findings": [
            {"location": "review_packet", "observed_evidence": "source bytes are missing"},
            {"location": "scheduler.py", "observed_evidence": "The worker can be orphaned."},
        ],
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0) == ""


def test_incomplete_packet_does_not_erase_an_independent_finding():
    packet = _packet()
    packet["TESTS"] = []
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "missing evidence"},
        "findings": [{"location": "scheduler.py", "observed_evidence": "The worker can be orphaned."}],
    }
    assert MODULE.targeted_repair_reason(result, "", packet, 0) == ""


def test_incomplete_packet_with_finding_gap_and_risk_never_retries():
    packet = _packet()
    packet["TESTS"] = []
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "The review packet is empty."},
        "findings": [{"location": "scheduler.py", "observed_evidence": "The worker can be orphaned."}],
        "test_assertion_gaps": [{"requirement_id": "R1", "gap": "Recovery is untested."}],
        "residual_risks": ["A worker may remain orphaned."],
    }
    assert MODULE.targeted_repair_reason(result, "", packet, 0) == ""
    assert result["findings"][0]["location"] == "scheduler.py"
    assert result["test_assertion_gaps"][0]["gap"] == "Recovery is untested."
    assert result["residual_risks"] == ["A worker may remain orphaned."]


def test_pointer_wording_in_code_finding_is_not_a_transport_finding():
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "The review packet is empty."},
        "findings": [{
            "location": "scheduler.py",
            "observed_evidence": "The pointer can identify the wrong process.",
            "required_fix": "Validate the pointer before use.",
        }],
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0) == ""


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("test_assertion_gaps", [{"requirement_id": "R1", "gap": "No test proves recovery."}]),
        ("residual_risks", ["The worker can be orphaned after a partial launch."]),
    ],
)
def test_packet_repair_does_not_discard_independent_review_evidence(field, value):
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "The review packet is empty."},
        field: value,
    }
    assert MODULE.targeted_repair_reason(result, "", _packet(), 0) == ""
