"""Grumpy page planning scopes receipts per page and preserves parent manifests."""

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("grumpy_page_planning_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate


def _fixture():
    artifacts, pages, reviews = fixture._fixture()
    pointer = {"memory_id": "sm-test", "source_packet_sha256": "a" * 64,
               "verified": True, "retention_verified": True}
    original = {"TASK": "Review every source page.", "ACCEPTANCE_CRITERIA": ["Inspect source."],
                "DIFF_OR_FILES": [artifacts[0]["path"]],
                "TESTS": ["T1|assertion=source inspected|covers=AC-001|status=PASS"],
                "EVIDENCE": [{"id": "e1", "criterion_id": "AC-001", "test_or_locus": "tests",
                              "input_boundary": "fixture", "observed_outcome": "pass", "status": "pass",
                              "artifact_ref": "inline:test"}],
                "KNOWN_CONSTRAINTS": ["local only"], "OUT_OF_SCOPE": ["deployment"],
                "FULL_ARTIFACTS": artifacts,
                "PROVENANCE": {"provenance_verified": True, "complete_packet": True,
                               "pointer_verified": True, "repo_or_scope": "fixture", "base_revision": "a" * 40,
                               "temporary_evidence_pointer": pointer,
                               "full_artifacts_transport": gate.full_artifacts_transport_attestation({"FULL_ARTIFACTS": artifacts})}}
    lanes = []
    for lane_index in range(2):
        lane_id = f"lane-{lane_index}"
        receipts = []
        for page_index, review in enumerate(reviews):
            receipt = copy.deepcopy(review["route_receipts"][0])
            receipt["lane_id"] = lane_id
            receipt["request_id"] = f"{lane_id}-{page_index}"
            receipt["evidence_ref"] = f"evidence-{lane_id}-{page_index}"
            receipts.append(receipt)
        lanes.append({"lane_id": lane_id, "status": "ok", "decision": "no_blocking_defect_found",
                      "blocking_findings": 0, "route_receipts": receipts, "findings_summary": [],
                      "reviewer_findings": [], "source_page_coverage": {
                          "complete": True, "expected_page_count": len(pages),
                          "covered_page_indices": list(range(len(pages))),
                          "expected_route_receipt_count": len(receipts)}})
    return original, pages, lanes


def _plan(original, pages, lanes, budget=44000):
    return gate.grumpy_packets_for_source_pages(
        original, lanes, pages, requested_budget=budget, max_diff_chars=12000,
        max_tests_chars=4000, max_constraints_chars=1000, pointer_already_verified=True,
        verified_source_packet_sha256="a" * 64)


def test_each_verified_page_keeps_scoped_receipts_and_parent_global_attestations():
    original, pages, lanes = _fixture()
    packets, selected = _plan(original, pages, lanes)
    assert len(packets) == len(pages) and selected <= 44000
    expected_plan = [gate.source_page_receipt(item) for item in pages]
    lane_manifest = [
        {
            "lane_id": lane["lane_id"],
            "receipt_count": len(lane["route_receipts"]),
            "receipts_sha256": gate.canonical_json_sha256(lane["route_receipts"]),
        }
        for lane in lanes
    ]
    expected_global_receipt_count = sum(item["receipt_count"] for item in lane_manifest)
    expected_global_receipt_digest = gate.canonical_json_sha256(lane_manifest)
    for packet, page in zip(packets, pages):
        assert packet["SOURCE_PAGES"] == [page]
        assert gate._restore_grumpy_page_plan(packet) == [gate.source_page_receipt(page)]
        evidence = gate.compact_grumpy_lane_evidence(packet["SDLC_REVIEW_EVIDENCE"])
        assert [len(lane["route_receipts"]) for lane in evidence["lanes"]] == [1, 1]
        execution = packet["GATE_EXECUTION_EVIDENCE"]
        assert execution["all_lane_receipts_present"] is True
        assert execution["source_page_plan_verified_by_parent"] is True
        assert execution["source_page_review_plan_count"] == len(expected_plan)
        assert execution["source_page_review_plan_sha256"] == gate.canonical_json_sha256(expected_plan)
        assert execution["global_receipt_set_verified_by_parent"] is True
        assert execution["all_global_lane_receipts_present"] is True
        assert execution["global_expected_route_receipt_count"] == expected_global_receipt_count
        assert execution["global_route_receipt_manifest_sha256"] == expected_global_receipt_digest


@pytest.mark.parametrize("mutation", ["pointer_unverified", "pointer_digest_changed", "conflicting_pointer_digests", "manifest_changed", "missing_receipt", "wrong_receipt", "duplicate_request", "incomplete_lane", "bad_decision", "bad_count", "untyped_indices"])
def test_invalid_parent_or_lane_evidence_rejects_the_entire_plan(mutation):
    original, pages, lanes = _fixture()
    if mutation == "pointer_unverified":
        original["PROVENANCE"]["pointer_verified"] = False
    elif mutation == "pointer_digest_changed":
        original["PROVENANCE"]["temporary_evidence_pointer"]["source_packet_sha256"] = "b" * 64
    elif mutation == "conflicting_pointer_digests":
        original["PROVENANCE"]["temporary_evidence_pointer"]["packet_sha256"] = "b" * 64
    elif mutation == "manifest_changed":
        original["FULL_ARTIFACTS"][0]["content"] += "changed"
    elif mutation == "missing_receipt":
        lanes[0]["route_receipts"].pop()
    elif mutation == "wrong_receipt":
        lanes[0]["route_receipts"][0]["source_delivery"]["sha256"] = "0" * 64
    elif mutation == "duplicate_request":
        lanes[1]["route_receipts"][0]["request_id"] = lanes[0]["route_receipts"][0]["request_id"]
    elif mutation == "incomplete_lane":
        lanes[0]["source_page_coverage"]["complete"] = False
    elif mutation == "bad_decision":
        lanes[0]["decision"] = "unknown"
    elif mutation == "bad_count":
        lanes[0]["blocking_findings"] = True
    else:
        lanes[0]["source_page_coverage"]["covered_page_indices"][0] = False
    with pytest.raises(ValueError):
        _plan(original, pages, lanes)


@pytest.mark.parametrize("digest", ["", "a" * 63, "A" * 64, "g" * 64, None])
def test_hydrated_digest_must_be_a_valid_matching_sha256(digest):
    original, pages, lanes = _fixture()
    with pytest.raises(ValueError, match="hydrated source packet"):
        gate.grumpy_packets_for_source_pages(
            original, lanes, pages, requested_budget=44000, max_diff_chars=12000,
            max_tests_chars=4000, max_constraints_chars=1000,
            pointer_already_verified=True, verified_source_packet_sha256=digest)


def test_oversized_independent_finding_cannot_be_dropped_to_make_a_plan_fit():
    original, pages, lanes = _fixture()
    lanes[0]["reviewer_findings"] = [{"chunk_index": 1, "findings": [], "residual_risks": ["x" * 100000]}]
    with pytest.raises(ValueError, match="preflight failed"):
        _plan(original, pages, lanes, budget=56000)


@pytest.mark.parametrize("mutation", ["lost_receipt", "changed_gate_flag"])
def test_packet_fitting_cannot_silently_change_review_evidence(monkeypatch, mutation):
    original, pages, lanes = _fixture()

    def unsafe_fit(packet, budget):
        packet = copy.deepcopy(packet)
        if mutation == "lost_receipt":
            packet["SDLC_REVIEW_EVIDENCE"]["lanes"][0]["route_receipts"].pop()
        else:
            packet["GATE_EXECUTION_EVIDENCE"]["all_lane_receipts_present"] = False
        return packet, budget

    monkeypatch.setattr(gate, "compatible_grumpy_packet_for_budget", unsafe_fit)
    with pytest.raises(ValueError):
        _plan(original, pages, lanes)
