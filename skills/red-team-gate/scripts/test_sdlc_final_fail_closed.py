"""The parent must not mistake incomplete SDLC reviewer output for a pass."""

import copy
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("sdlc_final_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate
LANE = "solid_snake"


def clean_result():
    return {"merge_decision": {"decision": "no_blocking_defect_found"},
            "findings": [], "test_assertion_gaps": [], "residual_risks": [],
            "prompt_injection_attempts": []}


@pytest.mark.parametrize("result", [None, [], {}, {"merge_decision": None},
    {"merge_decision": {"decision": "unexpected"}},
    {"merge_decision": {"decision": 1}}])
def test_non_object_missing_or_unknown_decision_is_rejected(result):
    decision, _count, error = gate.summarize_reviewer_result(result, reviewer_label=LANE)
    assert decision == "" and error


@pytest.mark.parametrize("field,value", [
    ("findings", None), ("findings", [{"blocking": "false"}]),
    ("test_assertion_gaps", None), ("residual_risks", None),
    ("prompt_injection_attempts", None),
])
def test_missing_or_untyped_result_fields_fail_closed(field, value):
    result = clean_result()
    result[field] = value
    decision, _count, error = gate.summarize_reviewer_result(result, reviewer_label=LANE)
    assert decision == "" and error


def test_blocking_finding_overrides_a_clean_decision():
    result = clean_result()
    result["findings"] = [{"blocking": True}]
    assert gate.summarize_reviewer_result(result, reviewer_label=LANE) == ("block", 1, "")


@pytest.mark.parametrize("field,value", [
    ("findings", [{"blocking": False}]),
    ("test_assertion_gaps", [{"gap": "missing test"}]),
    ("residual_risks", ["unresolved race"]),
    ("prompt_injection_attempts", [{"detail": "unresolved"}]),
])
def test_unresolved_observations_prevent_clean_result(field, value):
    result = clean_result()
    result[field] = value
    assert gate.summarize_reviewer_result(result, reviewer_label=LANE)[0] == "insufficient_evidence"


def test_only_verified_transport_disposition_can_be_accepted():
    result = clean_result()
    result["findings"] = [{"blocking": False, "disposition": "verified_source_page_scope"}]
    assert gate.summarize_reviewer_result(result, reviewer_label=LANE)[0] == "insufficient_evidence"
    assert gate.summarize_reviewer_result(result, reviewer_label=LANE,
        transport_resolution_verified=True)[0] == "no_blocking_defect_found"


@pytest.mark.parametrize("mutation", ["request", "source_digest", "lane", "page", "missing_route", "missing_receipt"])
def test_lane_result_must_match_its_final_page_and_local_route(mutation):
    _artifacts, pages, reviews = fixture._fixture()
    page = pages[0]
    result = copy.deepcopy(reviews[0]["result"])
    receipt = gate.compact_route_receipt({"route_evidence": result["route_evidence"]}, lane_id=LANE)
    receipt["source_page"] = gate.source_page_receipt(page)
    receipt["dispatch_attempt"] = "initial"
    assert gate.reviewer_result_matches_final_route(result, receipt, lane_id=LANE, source_page=page)
    if mutation == "request":
        result["route_evidence"]["request_id"] = "another-request"
    elif mutation == "source_digest":
        result["route_evidence"]["source_delivery"]["sha256"] = "b" * 64
    elif mutation == "lane":
        receipt["lane_id"] = "another_lane"
    elif mutation == "page":
        receipt["source_page"]["page_sha256_full"] = "b" * 64
    elif mutation == "missing_route":
        del result["route_evidence"]
    else:
        receipt = None
    assert not gate.reviewer_result_matches_final_route(result, receipt, lane_id=LANE, source_page=page)


@pytest.mark.parametrize("review_decision,expected_status,expected_decision,expected_blockers", [
    ("no_blocking_defect_found", "ok", "no_blocking_defect_found", 0),
    ("unexpected", "failed", "insufficient_evidence", 1),
    (None, "failed", "insufficient_evidence", 1),
    ("contradictory_blocker", "ok", "block", 1),
    ("non_object", "failed", "insufficient_evidence", 1),
])
def test_main_aggregates_only_valid_sdlc_decisions(
    tmp_path, monkeypatch, review_decision, expected_status, expected_decision, expected_blockers,
):
    """Exercise the real parent loop with a fake child and no network or model."""
    preflight_path = Path(__file__).with_name("test_lane_source_preflight.py")
    preflight_spec = importlib.util.spec_from_file_location("sdlc_main_packet_fixture", preflight_path)
    preflight = importlib.util.module_from_spec(preflight_spec)
    sys.modules[preflight_spec.name] = preflight
    preflight_spec.loader.exec_module(preflight)
    packet = tmp_path / "packet.json"
    config = tmp_path / "config.json"
    packet.write_text(json.dumps(preflight._packet(2)))
    # Exercise the shared-runtime default rather than an explicit host path.
    config.write_text(json.dumps({"lanes": [{"id": LANE, "status": "enabled"}]}))
    monkeypatch.setattr(gate, "gate_prompt_contract_errors", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_token_capacity", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_model_check_interface", lambda: {"status": "available"})
    monkeypatch.setattr(gate, "ensure_temporary_evidence_pointer", lambda original, *_, **__: original)
    monkeypatch.setattr(gate, "DEFAULT_REVIEW_TMPDIR", tmp_path / "review-tmp")
    _artifacts, _pages, reviews = fixture._fixture()
    result = copy.deepcopy(reviews[0]["result"])
    result["route_evidence"]["source_delivery"] = {
        "transport": "inline_source_suffix", "complete": True,
        "size_bytes": 256, "sha256": "a" * 64,
    }
    if review_decision == "contradictory_blocker":
        result["findings"] = [{"blocking": True}]
    elif review_decision == "non_object":
        result = None
    else:
        result["merge_decision"]["decision"] = review_decision

    def fake_child(cmd, **_kwargs):
        output = Path(cmd[cmd.index("--output") + 1])
        output.write_text(json.dumps(result))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    captured = []

    class StopBeforeGrumpy(Exception):
        pass

    def capture_aggregated_lanes(_packet, lanes, *_args, **_kwargs):
        captured.extend(lanes)
        raise StopBeforeGrumpy

    monkeypatch.setattr(gate.subprocess, "run", fake_child)
    monkeypatch.setattr(gate, "build_grumpy_packet", capture_aggregated_lanes)
    monkeypatch.setattr(sys, "argv", ["review", "--input", str(packet), "--config", str(config),
        "--output", str(tmp_path / "out.json"), "--raw-dir", str(tmp_path / "raw"),
        "--disable-auto-superpowers", "--local"])
    with pytest.raises(StopBeforeGrumpy):
        gate.main()
    assert len(captured) == 1
    assert captured[0]["status"] == expected_status
    assert captured[0]["decision"] == expected_decision
    assert captured[0]["blocking_findings"] == expected_blockers
