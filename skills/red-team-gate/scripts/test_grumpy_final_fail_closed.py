"""The parent gate must reject incomplete or contradictory Grumpy output."""

import copy
import importlib.util
import sys
from pathlib import Path

import pytest


fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("grumpy_final_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate


def _decision(grumpy_decision, **overrides):
    args = dict(blocking_sdlc=False, insufficient_sdlc=False, failed_sdlc=False,
                grumpy_returncode=0, grumpy_parse_error="", grumpy_route_receipts_valid=True,
                grumpy_decision=grumpy_decision, failed_inline_doc=False)
    args.update(overrides)
    return gate.final_review_decision(**args)


@pytest.mark.parametrize("value", ["", "unexpected", None, 3, {"decision": "pass"}])
def test_missing_or_invalid_grumpy_decision_cannot_pass(value):
    decision, reasons = _decision(value)
    assert decision == "insufficient_evidence"
    assert any("decision is missing or invalid" in reason for reason in reasons)
    assert gate.final_exit_code(decision, 0, False) != 0


@pytest.mark.parametrize("value", ["", "unexpected", "block", "insufficient_evidence"])
def test_unknown_or_nonpassing_final_decision_has_nonzero_exit(value):
    assert gate.final_exit_code(value, 0, False) != 0


def test_blocking_finding_overrides_a_contradictory_clean_decision():
    result = {"merge_decision": {"decision": "no_blocking_defect_found"},
              "findings": [{"blocking": True}], "test_assertion_gaps": [], "residual_risks": []}
    decision, count, error = gate.summarize_grumpy_final_result(result)
    assert (decision, count, error) == ("block", 1, "")
    assert _decision(decision, grumpy_blocking_findings=count)[0] == "block"


def test_route_receipt_cannot_default_to_verified():
    decision, reasons = gate.final_review_decision(
        blocking_sdlc=False, insufficient_sdlc=False, failed_sdlc=False,
        grumpy_returncode=0, grumpy_parse_error="",
        grumpy_decision="no_blocking_defect_found", failed_inline_doc=False,
    )
    assert decision == "insufficient_evidence"
    assert any("route receipt" in reason for reason in reasons)


def test_blocking_finding_count_cannot_default_to_zero():
    decision, reasons = _decision("no_blocking_defect_found")
    assert decision == "insufficient_evidence"
    assert any("finding count is invalid" in reason for reason in reasons)


def test_valid_clean_result_with_verified_route_can_pass():
    result = {"merge_decision": {"decision": "no_blocking_defect_found"},
              "findings": [], "test_assertion_gaps": [], "residual_risks": []}
    decision, count, error = gate.summarize_grumpy_final_result(result)
    final, _reasons = _decision(decision, grumpy_blocking_findings=count)
    assert error == "" and final == "no_blocking_defect_found"
    assert gate.final_exit_code(final, 0, False) == 0


@pytest.mark.parametrize("mutation", ["missing_merge", "bad_decision", "missing_findings",
                                       "untyped_blocking", "missing_gaps", "missing_risks"])
def test_incomplete_result_is_rejected(mutation):
    result = {"merge_decision": {"decision": "no_blocking_defect_found"},
              "findings": [], "test_assertion_gaps": [], "residual_risks": []}
    if mutation == "missing_merge":
        del result["merge_decision"]
    elif mutation == "bad_decision":
        result["merge_decision"]["decision"] = []
    elif mutation == "missing_findings":
        del result["findings"]
    elif mutation == "untyped_blocking":
        result["findings"] = [{"blocking": "false"}]
    elif mutation == "missing_gaps":
        del result["test_assertion_gaps"]
    else:
        del result["residual_risks"]
    decision, _count, error = gate.summarize_grumpy_final_result(result)
    assert decision == "" and error
    assert _decision(decision, grumpy_parse_error=error)[0] == "insufficient_evidence"


@pytest.mark.parametrize("field,value", [
    ("findings", [{"blocking": False}]),
    ("test_assertion_gaps", [{"gap": "unresolved"}]),
    ("residual_risks", ["unresolved"]),
])
def test_unresolved_findings_gaps_or_risks_prevent_clean_result(field, value):
    result = {"merge_decision": {"decision": "no_blocking_defect_found"},
              "findings": [], "test_assertion_gaps": [], "residual_risks": []}
    result[field] = value
    assert gate.summarize_grumpy_final_result(result)[0] == "insufficient_evidence"


def test_transport_disposition_requires_verified_local_resolution():
    result = {"merge_decision": {"decision": "no_blocking_defect_found"},
              "findings": [{"blocking": False, "disposition": "verified_source_page_scope"}],
              "test_assertion_gaps": [], "residual_risks": []}
    assert gate.summarize_grumpy_final_result(result)[0] == "insufficient_evidence"
    assert gate.summarize_grumpy_final_result(result, transport_resolution_verified=True)[0] == "no_blocking_defect_found"


@pytest.mark.parametrize("mutation", ["request", "source_digest", "adapter", "missing_route"])
def test_final_result_must_match_the_actual_route_receipt(mutation):
    _artifacts, _pages, reviews = fixture._fixture()
    result = copy.deepcopy(reviews[0]["result"])
    result["route_evidence"]["source_delivery"] = {
        "transport": "inline_source_suffix", "complete": True,
        "size_bytes": 256, "sha256": "a" * 64,
    }
    receipt = gate.compact_route_receipt({"route_evidence": result["route_evidence"]}, lane_id="grumpy_final")
    receipt["source_page"] = gate.source_page_receipt(None)
    receipt["dispatch_attempt"] = "initial"
    assert gate.grumpy_result_matches_final_route(result, receipt)
    if mutation == "request":
        result["route_evidence"]["request_id"] = "different-request"
    elif mutation == "source_digest":
        result["route_evidence"]["source_delivery"]["sha256"] = "b" * 64
    elif mutation == "adapter":
        result["route_evidence"]["adapter_id"] = "different-adapter"
    else:
        del result["route_evidence"]
    assert not gate.grumpy_result_matches_final_route(result, receipt)
