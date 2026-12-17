from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME = SKILL_ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-general-code-review"
LOADER = SourceFileLoader("grumpy_source_page_review_test", str(ENTRYPOINT))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = MODULE
SPEC.loader.exec_module(MODULE)


def _page(index: int) -> dict:
    return {
        "page_index": index,
        "page_count": 2,
        "path": "src/cache.py",
        "file_sha256_full": "a" * 64,
        "page_sha256_full": str(index + 1) * 64,
        "byte_start": index * 100,
        "byte_end": (index + 1) * 100,
        "size_bytes": 100,
    }


def _result(decision: str = "no_blocking_defect_found", findings=None) -> dict:
    return {
        "merge_decision": {"decision": decision, "reason": "page reviewed"},
        "findings": list(findings or []),
        "acceptance_coverage": [
            {"requirement_id": "R1", "coverage": "unclear", "gap": "Sibling page is reviewed separately."}
        ],
        "adversarial_checks_performed": {
            key: "checked within this verified page scope"
            for key in MODULE.GRUMPY_REQUIRED_CHECK_KEYS
        },
    }


def _route(page: dict, request_id: str) -> dict:
    return {
        "lane_id": "grumpy_source_page",
        "router_url": "http://127.0.0.1:11888/v1",
        "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1",
        "model_alias": MODULE.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False,
        "direct_backend_used": False,
        "route_evidence_verified": True,
        "route_header_consistent": True,
        "request_id": request_id,
        "evidence_ref": f"local-router:{request_id}",
        "route_evidence_present": True,
        "source_page": MODULE.source_page_receipt(page),
        "dispatch_attempt": "source_page",
    }


def test_complete_grumpy_page_series_is_adjudication_eligible():
    pages = [_page(0), _page(1)]
    rows = [
        {
            "source_page": page,
            "result": _result(),
            "exit_code": 0,
            "parse_error": "",
            "route_receipt": _route(page, f"request-{index}"),
            "result_path": f"/tmp/grumpy-page-{index}.json",
            "sdlc_handoff_complete": True,
            "sdlc_findings_count": 0,
            "sdlc_findings_sha256": "a" * 64,
            "sdlc_route_dispatch_count": 1,
            "input_packet_sha256": "b" * 64,
        }
        for index, page in enumerate(pages)
    ]

    evidence = MODULE.build_grumpy_source_page_evidence(pages, rows)

    assert evidence["complete"] is True
    assert evidence["adjudication_eligible"] is True
    assert evidence["reviewed_page_indices"] == [0, 1]
    assert evidence["route_receipt_ledger"]["dispatch_count"] == 2
    assert evidence["route_receipt_ledger"]["valid_dispatch_count"] == 2


def test_missing_or_nonlocal_page_receipt_fails_closed():
    pages = [_page(0), _page(1)]
    rows = [
        {
            "source_page": pages[0],
            "result": _result(),
            "exit_code": 0,
            "parse_error": "",
            "route_receipt": _route(pages[0], "request-0"),
            "sdlc_handoff_complete": True,
            "sdlc_findings_count": 0,
            "sdlc_findings_sha256": "a" * 64,
            "sdlc_route_dispatch_count": 1,
            "input_packet_sha256": "b" * 64,
        },
        {
            "source_page": pages[1],
            "result": _result(),
            "exit_code": 0,
            "parse_error": "",
            "route_receipt": {**_route(pages[1], "request-1"), "cloud_used": True},
        },
    ]

    evidence = MODULE.build_grumpy_source_page_evidence(pages, rows)

    assert evidence["complete"] is False
    assert evidence["adjudication_eligible"] is False
    assert evidence["route_receipts_valid_and_page_aligned"] is False
    assert evidence["route_receipt_ledger"]["invalid_receipts"]


def test_sdlc_route_receipts_survive_both_grumpy_compaction_tiers():
    pages = [_page(0), _page(1)]
    raw = {
        "coverage": {"expected_lanes": ["lane-a"], "completed_lanes": ["lane-a"]},
        "lanes": [{
            "lane_id": "lane-a",
            "status": "ok",
            "decision": "insufficient_evidence",
            "blocking_findings": 0,
            "route_receipts": [
                {**_route(page, f"request-{index}"), "lane_id": "lane-a"}
                for index, page in enumerate(pages)
            ],
            "source_page_coverage": {"complete": True, "expected_route_receipt_count": 2},
            "reviewer_findings": [],
            "page_results": [],
        }],
    }

    compact = MODULE.compact_grumpy_lane_evidence(raw)
    tight = MODULE.compact_grumpy_lane_evidence_tight(compact)
    ledger = tight["route_receipt_ledger"]

    assert ledger["dispatch_count"] == 2
    assert ledger["valid_dispatch_count"] == 2
    assert [row[1] for row in ledger["dispatches"]] == [0, 1]
    assert [row[3] for row in ledger["dispatches"]] == ["request-0", "request-1"]


def test_sdlc_page_handoff_rejects_malformed_receipts_or_findings_instead_of_dropping_them():
    page = _page(0)
    lane_results = [{
        "lane_id": "lane-a",
        "status": "ok",
        "decision": "no_blocking_defect_found",
        "page_results": [{
            "source_page": page,
            "route_receipts": [_route(page, "valid-request"), "malformed-receipt"],
            "findings": "malformed-findings",
            "exit_code": 0,
            "parse_error": "",
        }],
    }]

    handoff = MODULE.build_sdlc_page_handoff(lane_results, page)

    assert handoff["complete"] is False
    assert handoff["lanes"][0]["page_route_receipts_valid"] is False
    assert handoff["lanes"][0]["page_route_receipt_input_count"] == 2
    assert handoff["lanes"][0]["malformed_route_receipt_count"] == 1
    assert handoff["lanes"][0]["findings_field_valid"] is False
    assert handoff["lanes"][0]["malformed_finding_count"] == 1
    assert handoff["finding_count"] == 0
    assert handoff["route_receipt_ledger"]["dispatch_count"] == 1


def test_grumpy_page_blocker_is_not_overridden_by_final_synthesis():
    pages = [_page(0), _page(1)]
    rows = [
        {
            "source_page": pages[0],
            "result": _result("block", [{"id": "F1", "blocking": True}]),
            "exit_code": 0,
            "parse_error": "",
            "route_receipt": _route(pages[0], "request-0"),
            "sdlc_handoff_complete": True,
            "sdlc_findings_count": 0,
            "sdlc_findings_sha256": "a" * 64,
            "sdlc_route_dispatch_count": 1,
            "input_packet_sha256": "b" * 64,
        },
        {
            "source_page": pages[1],
            "result": _result(),
            "exit_code": 0,
            "parse_error": "",
            "route_receipt": _route(pages[1], "request-1"),
            "sdlc_handoff_complete": True,
            "sdlc_findings_count": 0,
            "sdlc_findings_sha256": "a" * 64,
            "sdlc_route_dispatch_count": 1,
            "input_packet_sha256": "b" * 64,
        },
    ]
    evidence = MODULE.build_grumpy_source_page_evidence(pages, rows)
    assert evidence["complete"] is True
    assert evidence["adjudication_eligible"] is False
    assert evidence["blocking_findings"] == 1

    decision, _ = MODULE.final_review_decision(
        blocking_sdlc=False,
        insufficient_sdlc=True,
        failed_sdlc=False,
        grumpy_returncode=0,
        grumpy_parse_error="",
        grumpy_route_receipts_valid=True,
        grumpy_decision="no_blocking_defect_found",
        grumpy_blocking_findings=0,
        failed_inline_doc=False,
        page_review_required=True,
        page_review_complete=evidence["complete"],
        page_review_blocking=evidence["page_review_blocked"] or evidence["blocking_findings"] > 0,
        page_scope_adjudication_valid=evidence["adjudication_eligible"],
    )
    assert decision == "block"


def test_verified_page_uncertainty_is_cleared_only_by_full_gate_conditions():
    decision, _ = MODULE.final_review_decision(
        blocking_sdlc=False,
        insufficient_sdlc=True,
        failed_sdlc=False,
        grumpy_returncode=0,
        grumpy_parse_error="",
        grumpy_route_receipts_valid=True,
        grumpy_decision="no_blocking_defect_found",
        grumpy_blocking_findings=0,
        failed_inline_doc=False,
        page_review_required=True,
        page_review_complete=True,
        page_review_blocking=False,
        page_scope_adjudication_valid=True,
    )
    assert decision == "no_blocking_defect_found"

    blocked, _ = MODULE.final_review_decision(
        blocking_sdlc=True,
        insufficient_sdlc=True,
        failed_sdlc=False,
        grumpy_returncode=0,
        grumpy_parse_error="",
        grumpy_route_receipts_valid=True,
        grumpy_decision="no_blocking_defect_found",
        grumpy_blocking_findings=0,
        failed_inline_doc=False,
        page_review_required=True,
        page_review_complete=True,
        page_review_blocking=False,
        page_scope_adjudication_valid=True,
    )
    assert blocked == "block"


def test_child_packet_budget_counts_bytes_excluded_from_normalized_review_text():
    packet = {
        "TASK": "bounded byte accounting test",
        "ACCEPTANCE_CRITERIA": ["Keep child packet below byte cap."],
        "DIFF_OR_FILES": "minimal",
        "TESTS": [],
        "PROVENANCE": {},
        "WRAPPER_ONLY_EVIDENCE": "x" * MODULE.MAX_REVIEW_PACKET_BYTES,
    }

    assert MODULE.checker_user_content_chars(packet) < 56_000
    assert MODULE.grumpy_packet_fits_budget(packet, 56_000) is False


def test_compaction_budget_search_is_bounded_and_descending():
    tiers = MODULE.bounded_descending_budget_tiers(12_000, 1_800)

    assert len(tiers) <= 16
    assert tiers[0] == 12_000
    assert tiers[-1] == 1_800
    assert tiers == sorted(set(tiers), reverse=True)


def test_page_handoff_refreshes_packet_digest_after_adding_sdlc_evidence():
    packet = {
        "TASK": "Verify page-scoped evidence digest.",
        "ACCEPTANCE_CRITERIA": ["The packet digest matches its final contents."],
        "DIFF_OR_FILES": "source page bytes are delivered by the page builder",
        "TESTS": [],
        "PROVENANCE": {},
    }
    MODULE.refresh_packet_attestation(packet)
    old_digest = packet["PROVENANCE"]["review_packet_hash"]

    MODULE.attach_sdlc_page_handoff(packet, [], _page(0))
    normalized, _packet_id, current_digest = MODULE.checker_normalized_packet(packet)

    assert packet["SDLC_REVIEW_EVIDENCE"]["complete"] is False
    assert old_digest != current_digest
    assert packet["PROVENANCE"]["review_packet_hash"] == current_digest
    assert normalized["SDLC_REVIEW_EVIDENCE"] == packet["SDLC_REVIEW_EVIDENCE"]


def test_sdlc_findings_are_omitted_only_after_complete_page_handoff_and_survive_tight_compaction():
    finding = {"id": "F-1", "title": "Visible SDLC finding body", "blocking": False}
    pages = [_page(0), _page(1)]
    evidence = {
        "findings_delivered_to_grumpy_page_reviews": True,
        "finding_handoff_receipt": {
            "complete": True,
            "expected_page_count": 2,
            "finding_count": 1,
            "pages": [
                {
                    "page_index": index,
                    "finding_count": 1 if index == 0 else 0,
                    "findings_sha256": "c" * 64,
                    "input_packet_sha256": "d" * 64,
                }
                for index in range(2)
            ],
        },
        "coverage": {"expected_lanes": ["lane-a"], "completed_lanes": ["lane-a"]},
        "lanes": [{
            "lane_id": "lane-a",
            "status": "ok",
            "decision": "insufficient_evidence",
            "blocking_findings": 0,
            "route_receipts": [],
            "source_page_coverage": {"complete": True, "expected_page_count": 2},
            "reviewer_findings": [{"source_page": pages[0], "findings": [finding]}],
            "page_results": [
                {
                    "source_page": page,
                    "findings": [finding] if index == 0 else [],
                    "route_receipts": [_route(page, f"sdlc-{index}")],
                    "exit_code": 0,
                    "parse_error": "",
                }
                for index, page in enumerate(pages)
            ],
        }],
    }

    compact = MODULE.compact_grumpy_lane_evidence(evidence)
    tight = MODULE.compact_grumpy_lane_evidence_tight(compact)

    assert compact["finding_handoff"]["complete"] is True
    assert compact["finding_handoff"]["finding_count"] == 1
    assert "reviewer_findings" not in compact["lanes"][0]
    assert tight["finding_handoff"] == compact["finding_handoff"]
    assert "reviewer_findings" not in tight["lanes"][0]
    assert "Visible SDLC finding body" not in str(tight)


def test_incomplete_page_handoff_retains_full_sdlc_finding_bodies():
    finding = {"id": "F-1", "title": "Must remain visible", "blocking": True}
    evidence = {
        "findings_delivered_to_grumpy_page_reviews": False,
        "coverage": {"expected_lanes": ["lane-a"]},
        "lanes": [{
            "lane_id": "lane-a",
            "status": "ok",
            "decision": "block",
            "blocking_findings": 1,
            "reviewer_findings": [{"page_index": 0, "findings": [finding]}],
            "page_results": [],
        }],
    }

    compact = MODULE.compact_grumpy_lane_evidence(evidence)

    assert "finding_handoff" not in compact
    assert "reviewer_findings" in compact["lanes"][0]
    assert "Must remain visible" in str(compact["lanes"][0]["reviewer_findings"])


def test_page_delivery_attestation_requires_complete_routes_and_sdlc_handoffs():
    pages = [_page(0), _page(1)]
    finding = {"id": "F-1", "title": "delivery test"}
    packet = {"SDLC_REVIEW_EVIDENCE": {
        "coverage": {"expected_lanes": ["lane-a"]},
        "lanes": [{
            "lane_id": "lane-a",
            "source_page_coverage": {"complete": True, "expected_page_count": 2},
            "page_results": [
                {
                    "source_page": page,
                    "findings": [finding] if index == 0 else [],
                    "route_receipts": [_route(page, f"sdlc-{index}")],
                    "exit_code": 0,
                    "parse_error": "",
                }
                for index, page in enumerate(pages)
            ],
        }],
    }, "GATE_EXECUTION_EVIDENCE": {
        "source_page_review_plan": [MODULE.source_page_receipt(page) for page in pages],
    }}
    page_evidence = {
        "required": True,
        "complete": True,
        "page_sequence_complete": True,
        "route_receipts_valid_and_page_aligned": True,
        "sdlc_findings_delivery_complete": True,
        "expected_page_count": 2,
        "parsed_page_result_count": 2,
        "sdlc_findings_expected_count": 1,
        "sdlc_findings_delivered_count": 1,
        "pages": [],
    }
    for index in range(2):
        handoff = MODULE.build_sdlc_page_handoff(
            packet["SDLC_REVIEW_EVIDENCE"]["lanes"],
            packet["GATE_EXECUTION_EVIDENCE"]["source_page_review_plan"][index],
        )
        page_evidence["pages"].append({
            "page_index": index,
            "sdlc_handoff_complete": True,
            "sdlc_findings_count": handoff["finding_count"],
            "sdlc_findings_sha256": handoff["findings_sha256"],
            "sdlc_route_dispatch_count": handoff["route_receipt_ledger"]["dispatch_count"],
            "input_packet_sha256": "b" * 64,
        })

    assert MODULE.attest_sdlc_findings_delivered_to_grumpy_pages(packet, page_evidence) is True
    assert packet["SDLC_REVIEW_EVIDENCE"]["findings_delivered_to_grumpy_page_reviews"] is True
    assert MODULE.sdlc_finding_handoff_receipt_valid(
        packet["SDLC_REVIEW_EVIDENCE"]["finding_handoff_receipt"]
    ) is True

    page_evidence["pages"][0]["sdlc_findings_sha256"] = "e" * 64
    assert MODULE.attest_sdlc_findings_delivered_to_grumpy_pages(packet, page_evidence) is False
    first_page_handoff = MODULE.build_sdlc_page_handoff(
        packet["SDLC_REVIEW_EVIDENCE"]["lanes"],
        packet["GATE_EXECUTION_EVIDENCE"]["source_page_review_plan"][0],
    )
    page_evidence["pages"][0]["sdlc_findings_sha256"] = first_page_handoff["findings_sha256"]
    page_evidence["route_receipts_valid_and_page_aligned"] = False
    assert MODULE.attest_sdlc_findings_delivered_to_grumpy_pages(packet, page_evidence) is False
    assert packet["SDLC_REVIEW_EVIDENCE"]["findings_delivered_to_grumpy_page_reviews"] is False
