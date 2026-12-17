#!/usr/bin/env python3
"""Regression tests for lossless, per-lane source-page coverage."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = SKILL_ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME_ROOT / "lib"))
ENTRYPOINT = RUNTIME_ROOT / "bin" / "primus-general-code-review"
LOADER = importlib.machinery.SourceFileLoader("primus_general_code_review_source_pages_test", str(ENTRYPOINT))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load Red-Team Gate review wrapper")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_page_criteria_aggregate_rejects_every_unresolved_issue_class():
    packet = _verified_page_packet()
    packet["ACCEPTANCE_CRITERIA"] = [
        {"criterion_id": "AC-001", "text": "criterion one"},
        {"criterion_id": "AC-002", "text": "criterion two"},
    ]
    packet["TESTS"] = [
        "T1|assertion=criterion one|covers=AC-001|status=PASS",
        "T2|assertion=criterion two|covers=AC-002|status=PASS",
    ]
    clean_pages = [
        {"source_page": {"page_index": 0}, "result": _page_result(0, "R1")},
        {"source_page": {"page_index": 1}, "result": _page_result(1, "R2")},
    ]
    for field in ("findings", "test_assertion_gaps", "residual_risks", "prompt_injection_attempts"):
        pages = MODULE.deep_copy_json(clean_pages)
        pages[0]["result"][field].append({"detail": f"unresolved {field}"})
        summary = MODULE.build_page_criteria_coverage(pages, packet, 2)
        assert summary["complete"] is False, field
        assert summary["issue_count"] == 1, field
        assert any(field in blocker for blocker in summary["blockers"]), field


def test_explicit_local_router_evidence_failure_is_detected_but_model_text_is_not(tmp_path):
    raw_path = tmp_path / "router.raw.json"
    failure = {
        "status": "evidence_failure",
        "reason": "capacity_ledger_inconsistent",
        "message": "local review request ended without attributable completion evidence",
        "request_hash": "a" * 64,
    }
    raw_path.write_text(json.dumps(failure), encoding="utf-8")
    detected = MODULE.local_router_evidence_failure(raw_path)
    assert detected is not None
    assert detected["reason"] == "capacity_ledger_inconsistent"
    assert detected["request_hash"] == "a" * 64

    model_output_path = tmp_path / "model.raw.json"
    model_output_path.write_text(
        json.dumps({"raw_model_output": json.dumps(failure)}),
        encoding="utf-8",
    )
    assert MODULE.local_router_evidence_failure(model_output_path) is None


def test_durable_review_input_is_atomic_and_private(tmp_path):
    target = tmp_path / "inputs" / "page.json"
    MODULE.write_durable_json(target, {"page": "exact source bytes"})
    assert json.loads(target.read_text(encoding="utf-8")) == {"page": "exact source bytes"}
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not list(target.parent.glob("*.tmp"))


def test_any_grumpy_finding_prevents_empty_boat():
    decision, reasons = MODULE.final_review_decision(
        blocking_sdlc=False,
        insufficient_sdlc=False,
        failed_sdlc=False,
        grumpy_returncode=0,
        grumpy_parse_error="",
        grumpy_route_receipts_valid=True,
        grumpy_decision="no_blocking_defect_found",
        grumpy_findings_count=1,
        failed_inline_doc=False,
    )
    assert decision == "insufficient_evidence"
    assert "Grumpy reported unresolved findings" in reasons


def test_grumpy_prompt_and_schema_use_the_same_requirement_ids():
    prompt = (RUNTIME_ROOT / "prompts" / "grumpy_reviewer_compact_prompt_v1.md").read_text()
    schema = json.loads((RUNTIME_ROOT / "schemas" / "grumpy_compact_response_schema_v1.json").read_text())
    requirement_id = schema["properties"]["acceptance_coverage"]["items"]["properties"]["requirement_id"]
    assert requirement_id["pattern"] == "^R[0-9]+$"
    assert "canonical reviewer IDs (`R1`, `R2`" in prompt
    assert "test_assertions_extracted" not in prompt


def _expect_value_error(callable_, label: str) -> None:
    try:
        callable_()
    except ValueError:
        return
    raise AssertionError(f"{label} was accepted")


def _route_receipt(lane_id: str, page_index: int) -> dict:
    return {
        "lane_id": lane_id,
        "router_url": "http://127.0.0.1:11888/v1",
        "adapter_id": "local-router-adapter",
        "adapter_version": "1",
        "model_alias": MODULE.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False,
        "direct_backend_used": False,
        "route_evidence_verified": True,
        "route_header_consistent": True,
        "request_id": f"req-{lane_id}-{page_index}",
        "evidence_ref": f"evidence-{lane_id}-{page_index}",
        "route_evidence_present": True,
        "source_page": {
            "source_page_present": True,
            "page_index": page_index,
            "page_count": 2,
            "path": "repo/example.py",
            "file_sha256_full": "a" * 64,
            "byte_start": page_index * 256,
            "byte_end": (page_index + 1) * 256,
            "size_bytes": 256,
            "page_sha256_full": ("b" if page_index == 0 else "c") * 64,
        },
    }


def _verified_page_packet() -> dict:
    path = "repo/page-criteria.py"
    content = "def criterion():\n    return True\n" * 40
    artifact = {
        "path": path,
        "content": content,
        "file_sha256_full": MODULE._source_content_sha256(content, path),
    }
    pages = MODULE._source_review_pages_from_artifacts([artifact], page_bytes=256)
    samples, samples_sha256 = MODULE._source_file_samples_from_artifacts([artifact])
    pointer = {
        "memory_id": "page-criteria-parent",
        "verified": True,
        "retention_verified": True,
        "content_sha256": "b" * 64,
        "source_packet_sha256": "a" * 64,
    }
    packet = {
        "DIFF_OR_FILES": [{"path": path, "diff": "return True"}],
        "PROVENANCE": {
            "provenance_verified": True,
            "complete_packet": True,
            "temporary_evidence_pointer": pointer,
            "full_artifacts_transport": {
                "transport": "pointer_backed_complete_bytes",
                "complete_bytes_stored": True,
                "inline_bytes_in_lane": False,
                "artifact_refs": [path],
                "file_sha256_full": [artifact["file_sha256_full"]],
            },
        },
    }
    return MODULE._attach_source_review_page(
        packet,
        pointer=pointer,
        source_page=pages[0],
        source_samples=samples,
        source_samples_sha256=samples_sha256,
        lane_id="page-criteria-test",
    )


def _page_result(page_index: int, clear_requirement: str) -> dict:
    statuses = {"R1": "ambiguous", "R2": "ambiguous"}
    statuses[clear_requirement] = "clear"
    coverage = []
    for requirement_id in ("R1", "R2"):
        if statuses[requirement_id] == "clear":
            test_id = "T1" if requirement_id == "R1" else "T2"
            coverage.append({
                "requirement_id": requirement_id,
                "covered_by_tests": [test_id],
                "coverage": "covered",
                "implementation_evidence": f"page {page_index} implements {requirement_id}",
                "test_evidence": f"{test_id} asserts {requirement_id}",
                "gap": "",
                "no_block_justification": "Implementation and test evidence are visible.",
            })
        else:
            coverage.append({
                "requirement_id": requirement_id,
                "covered_by_tests": [],
                "coverage": "unclear",
                "implementation_evidence": "",
                "test_evidence": "",
                "gap": "",
                "no_block_justification": "This page does not cover the criterion.",
            })
    return {
        "requirements_extracted": [
            {"id": rid, "requirement": rid, "source": "ACCEPTANCE_CRITERIA", "status": statuses[rid]}
            for rid in ("R1", "R2")
        ],
        "acceptance_coverage": coverage,
        "test_assertions_extracted": [
            {"id": "T1", "assertion": "criterion one", "source": "TESTS", "covers_requirements": ["R1"], "strength": "strong"},
            {"id": "T2", "assertion": "criterion two", "source": "TESTS", "covers_requirements": ["R2"], "strength": "strong"},
        ],
        "findings": [],
        "test_assertion_gaps": [],
        "residual_risks": [],
        "prompt_injection_attempts": [],
    }


def main() -> int:
    content = ("αβ source line\n" * 80) + "tail\n"
    digest = MODULE._source_content_sha256(content, "repo/example.py")
    artifact = {
        "path": "repo/example.py",
        "content": content,
        "file_sha256_full": digest,
        "size_bytes": len(content.encode("utf-8")),
    }
    pages = MODULE._source_review_pages_from_artifacts([artifact], page_bytes=256)
    assert len(pages) > 2
    coverage = MODULE.validate_source_review_page_sequence(pages)
    assert [row["page_index"] for row in coverage] == list(range(len(pages)))
    assert all(row["page_count"] == len(pages) for row in coverage)

    max_page_content = "z" * (MODULE.SOURCE_REVIEW_PAGE_MAX_BYTES + 1)
    max_page_artifact = {
        "path": "repo/max-page.py",
        "content": max_page_content,
        "file_sha256_full": MODULE._source_content_sha256(
            max_page_content, "repo/max-page.py"
        ),
    }
    default_pages = MODULE._source_review_pages_from_artifacts([max_page_artifact])
    assert [page["size_bytes"] for page in default_pages] == [
        MODULE.SOURCE_REVIEW_PAGE_MAX_BYTES,
        1,
    ]

    _expect_value_error(
        lambda: MODULE.validate_source_review_page_sequence(pages[:-1]),
        "missing terminal source page",
    )
    duplicate = MODULE.deep_copy_json(pages)
    duplicate[1] = MODULE.deep_copy_json(duplicate[0])
    _expect_value_error(
        lambda: MODULE.validate_source_review_page_sequence(duplicate),
        "duplicate source page",
    )
    reordered = MODULE.deep_copy_json(pages)
    reordered[0], reordered[1] = reordered[1], reordered[0]
    _expect_value_error(
        lambda: MODULE.validate_source_review_page_sequence(reordered),
        "out-of-order source pages",
    )
    inconsistent = MODULE.deep_copy_json(pages)
    inconsistent[-1]["page_count"] += 1
    _expect_value_error(
        lambda: MODULE.validate_source_review_page_sequence(inconsistent),
        "inconsistent source page count",
    )
    damaged = MODULE.deep_copy_json(pages)
    damaged[0]["content"] = damaged[0]["content"] + "tamper"
    _expect_value_error(
        lambda: MODULE.validate_source_review_page_sequence(damaged),
        "tampered source-page bytes",
    )
    oversized_content = "z" * (MODULE.SOURCE_REVIEW_PAGE_MAX_BYTES + 1)
    oversized = [{
        "schema": MODULE.SOURCE_REVIEW_PAGE_SCHEMA,
        "path": "repo/oversized.py",
        "file_sha256_full": MODULE._source_content_sha256(oversized_content, "repo/oversized.py"),
        "byte_start": 0,
        "byte_end": len(oversized_content),
        "content": oversized_content,
        "page_sha256_full": MODULE._source_content_sha256(oversized_content, "repo/oversized.py"),
        "size_bytes": len(oversized_content),
        "complete_file": True,
        "page_index": 0,
        "page_count": 1,
    }]
    _expect_value_error(
        lambda: MODULE.validate_source_review_page_sequence(oversized),
        "source page over configured byte cap",
    )

    calls: list[int] = []
    old_compatible = MODULE.compatible_lane_packets_for_budget
    try:
        def fake_compatible(_original, budget, **kwargs):
            page = kwargs.get("source_page")
            index = page["page_index"] if isinstance(page, dict) else None
            calls.append(index)
            return ([{"page_index": index, "lane_id": kwargs["lane_id"]}], budget)

        MODULE.compatible_lane_packets_for_budget = fake_compatible
        packets, packet_pages, selected = MODULE.lane_packets_for_source_pages(
            {"packet": "immutable"},
            12_000,
            source_pages=pages,
            pointer_already_verified=True,
            source_samples=[],
            source_samples_sha256="",
            lane_id="solid_snake",
            prior_route_receipts=[],
        )
    finally:
        MODULE.compatible_lane_packets_for_budget = old_compatible
    expected = list(range(len(pages)))
    assert calls == expected
    assert [packet["page_index"] for packet in packets] == expected
    assert [page["page_index"] for page in packet_pages if page] == expected
    assert selected == 12_000
    assert all(MODULE.checker_user_content_chars(packet) <= selected for packet in packets)

    old_compatible = MODULE.compatible_lane_packets_for_budget
    try:
        MODULE.compatible_lane_packets_for_budget = lambda _original, budget, **kwargs: (
            [{"inline": True, "lane_id": kwargs["lane_id"]}], budget
        )
        no_page_packets, no_page_refs, _ = MODULE.lane_packets_for_source_pages(
            {"packet": "inline"},
            12_000,
            source_pages=[],
            pointer_already_verified=True,
            source_samples=None,
            source_samples_sha256="",
            lane_id="inline_source",
        )
    finally:
        MODULE.compatible_lane_packets_for_budget = old_compatible
    assert no_page_packets and no_page_refs == [None]

    receipts = [_route_receipt("solid_snake", i) for i in range(2)]
    assert MODULE.route_receipt_pages_cover_plan(
        receipts + [dict(receipts[0], dispatch_attempt="retry")],
        [receipt["source_page"] for receipt in receipts],
    )
    assert not MODULE.route_receipt_pages_cover_plan(
        [receipts[0]],
        [receipt["source_page"] for receipt in receipts],
    )
    lane = {
        "lane_id": "solid_snake",
        "dimension": "hidden paths",
        "status": "ok",
        "decision": "no_blocking_defect_found",
        "blocking_findings": 0,
        "route_evidence": {"router_url": "http://127.0.0.1:11888/v1"},
        "route_receipts": receipts,
        "source_page_coverage": {
            "expected_page_count": 2,
            "covered_page_indices": [0, 1],
            "expected_source_review_packet_count": 2,
            "dispatched_review_call_count": 2,
            "expected_route_receipt_count": 2,
            "completed_review_call_count": 2,
            "complete": True,
        },
        "findings_summary": [],
        "reviewer_findings": [],
        "repair": {"attempts": 0, "final_status": "not_needed"},
    }
    compact = MODULE.compact_grumpy_lane_evidence({"coverage": {}, "lanes": [lane]})
    assert len(compact["lanes"]) == 1
    assert len(compact["lanes"][0]["route_receipts"]) == 2
    assert compact["lanes"][0]["source_page_coverage"]["covered_page_indices"] == [0, 1]
    assert compact["lanes"][0]["lane_id"] == "solid_snake"
    tight = MODULE.compact_grumpy_lane_evidence_tight({"coverage": {}, "lanes": [lane]})
    assert len(tight["lanes"][0]["route_receipts"]) == 2
    assert tight["lanes"][0]["source_page_coverage"]["complete"] is True

    packet = _verified_page_packet()
    packet["ACCEPTANCE_CRITERIA"] = [
        {"criterion_id": "AC-001", "text": "criterion one"},
        {"criterion_id": "AC-002", "text": "criterion two"},
    ]
    packet["TESTS"] = [
        "T1|assertion=criterion one|covers=AC-001|status=PASS",
        "T2|assertion=criterion two|covers=AC-002|status=PASS",
    ]
    page_rows = [
        {"source_page": {"page_index": 0, "path": "repo/a.py", "page_sha256_full": "c" * 64}, "result": _page_result(0, "R1")},
        {"source_page": {"page_index": 1, "path": "repo/b.py", "page_sha256_full": "d" * 64}, "result": _page_result(1, "R2")},
    ]
    criteria_coverage = MODULE.build_page_criteria_coverage(page_rows, packet, 2)
    assert criteria_coverage["complete"] is True
    assert criteria_coverage["page_coverage_complete"] is True
    assert [row["requirement_id"] for row in criteria_coverage["criteria"]] == ["R1", "R2"]
    assert criteria_coverage["criteria"][0]["clear_covered_page_indices"] == [0]
    assert criteria_coverage["criteria"][1]["clear_covered_page_indices"] == [1]

    missing_evidence_rows = MODULE.deep_copy_json(page_rows)
    missing_evidence_rows[0]["result"]["requirements_extracted"][0]["status"] = "missing_evidence"
    assert MODULE.build_page_criteria_coverage(missing_evidence_rows, packet, 2)["complete"] is False
    assert MODULE.build_page_criteria_coverage(page_rows[:1], packet, 2)["page_coverage_complete"] is False

    provisional_packet = _verified_page_packet()
    provisional_page_index = MODULE.verified_source_page_review_scope(
        provisional_packet
    )["page_index"]
    provisional_result = _page_result(0, "R1")
    provisional_result["merge_decision"] = {
        "decision": "insufficient_evidence",
        "reason": "R2 is ambiguous because this page does not contain its source.",
    }
    provisional_result["adversarial_checks_performed"] = {
        key: "Checked within this page's evidence scope."
        for key in MODULE.PAGE_SCOPE_REQUIRED_CHECKS
    }
    provisional_result["test_assertion_gaps"] = [{
        "requirement_id": "R2",
        "gap": (
            "Large-update recovery is not fully visible on page "
            f"{provisional_page_index}; the remaining logic is on later pages."
        ),
        "blocking": False,
    }]
    provisional_result["residual_risks"] = [
        "Page truncated mid-function; remaining logic reviewed in sibling pages."
    ]
    provisional_result["adversarial_checks_performed"]["why_no_block_is_justified"] = (
        "Not applicable: page-slice result; lane-wide no-block decision is deferred "
        "until all verified pages are reconciled."
    )
    assert MODULE.page_scope_only_insufficiency(provisional_result, provisional_packet) is True
    coverage_result, adjudication = MODULE.page_scope_coverage_result(
        provisional_result, provisional_packet
    )
    assert adjudication["disposition"] == "verified_source_page_scope"
    assert adjudication["page_index"] == provisional_page_index
    assert coverage_result["test_assertion_gaps"] == []
    assert coverage_result["residual_risks"] == []
    assert len(adjudication["test_assertion_gaps"]) == 1
    assert len(adjudication["residual_risks"]) == 1

    missing_interim_decision = MODULE.deep_copy_json(provisional_result)
    missing_interim_decision["adversarial_checks_performed"]["why_no_block_is_justified"] = (
        "not reported by model"
    )
    assert MODULE.page_scope_only_insufficiency(
        missing_interim_decision, provisional_packet
    ) is False

    provisional_result["test_assertion_gaps"].append({
        "requirement_id": "R1",
        "gap": "The recovery test omits the terminal retry assertion.",
        "blocking": True,
    })
    assert MODULE.page_scope_only_insufficiency(provisional_result, provisional_packet) is False
    unnormalized, no_adjudication = MODULE.page_scope_coverage_result(
        provisional_result, provisional_packet
    )
    assert no_adjudication == {}
    assert len(unnormalized["test_assertion_gaps"]) == 2

    wrong_page = MODULE.deep_copy_json(provisional_result)
    other_page_index = provisional_page_index + 1
    wrong_page["test_assertion_gaps"] = [{
        "requirement_id": "R2",
        "gap": (
            "Large-update recovery is not visible on page "
            f"{other_page_index}; implementation is on later pages."
        ),
    }]
    assert MODULE.page_scope_only_insufficiency(wrong_page, provisional_packet) is False

    valid_receipt = receipts[0]
    assert MODULE.local_route_receipt_valid(valid_receipt)
    invalid_receipt = dict(valid_receipt, cloud_used=True)
    assert not MODULE.local_route_receipt_valid(invalid_receipt)

    grumpy = MODULE.build_grumpy_packet(
        {"TASK": "source-page receipt regression"},
        [lane],
        1_800,
        500,
        120,
        source_page_review_plan=[receipt["source_page"] for receipt in receipts],
    )
    execution = grumpy["GATE_EXECUTION_EVIDENCE"]
    assert execution["route_receipt_count"] == 2
    assert execution["expected_route_receipt_count"] == 2
    assert execution["all_lane_receipts_present"] is True
    assert execution["all_source_pages_covered_by_every_lane"] is True
    assert execution["route_receipt_page_alignment"] is True
    misaligned_lane = MODULE.deep_copy_json(lane)
    misaligned_lane["route_receipts"][1]["source_page"] = receipts[0]["source_page"]
    misaligned = MODULE.build_grumpy_packet(
        {"TASK": "source-page receipt regression"},
        [misaligned_lane],
        1_800,
        500,
        120,
        source_page_review_plan=[receipt["source_page"] for receipt in receipts],
    )
    assert misaligned["GATE_EXECUTION_EVIDENCE"]["route_receipt_page_alignment"] is False

    print(f"source-page-coverage: pass ({len(pages)} pages; per-lane all-page dispatch proven)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
