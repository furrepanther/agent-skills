#!/usr/bin/env python3
"""Regression tests for lossless, per-lane source-page coverage."""

from __future__ import annotations

import importlib.machinery
import importlib.util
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
        "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1",
        "model_alias": MODULE.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False,
        "direct_backend_used": False,
        "route_evidence_verified": True,
        "route_header_consistent": True,
        "router_input_integrity": "unchunked-v1",
        "request_id": f"req-{lane_id}-{page_index}",
        "evidence_ref": f"evidence-{lane_id}-{page_index}",
        "route_evidence_present": True,
        "source_delivery": {
            "transport": "verified_source_page_suffix",
            "complete": True,
            "sha256": ("b" if page_index == 0 else "c") * 64,
            "size_bytes": 256,
            "page_index": page_index,
            "page_count": 2,
            "path": "repo/example.py",
            "file_sha256_full": "a" * 64,
            "byte_start": page_index * 256,
            "byte_end": (page_index + 1) * 256,
        },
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


def _focused_route_receipt(scope_id: str) -> dict:
    return {
        "lane_id": MODULE.SOLID_SNAKE_LANE_ID,
        "router_url": "http://127.0.0.1:11888/v1",
        "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1",
        "model_alias": MODULE.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False,
        "direct_backend_used": False,
        "route_evidence_verified": True,
        "route_header_consistent": True,
        "router_input_integrity": "unchunked-v1",
        "request_id": "req-solid-snake-" + scope_id,
        "evidence_ref": "evidence-solid-snake-" + scope_id,
        "route_evidence_present": True,
        "source_page": MODULE.source_page_receipt(None),
        "focus_scope_id": scope_id,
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
    restored = MODULE.compact_grumpy_lane_evidence(tight)
    assert restored["lanes"][0]["route_receipts"] == receipts
    assert restored["lanes"][0]["source_page_coverage"]["complete"] is True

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
    assert execution["all_full_source_pages_covered_by_full_source_lanes"] is True
    assert execution["solid_snake_focus_review_complete"] is True
    assert execution["all_required_review_coverage_complete"] is True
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

    focused_source = "def bridge_identity():\n    return 'PurpleCanyon'\n"
    focused_path = "repo/bridge_identity.py"
    focused_artifact = {
        "path": focused_path,
        "content": focused_source,
        "file_sha256_full": MODULE._source_content_sha256(focused_source, focused_path),
        "size_bytes": len(focused_source.encode("utf-8")),
    }
    pointer_sha = "d" * 64
    focused_original = {
        "TASK": "review a focused Solid Snake evidence lane",
        "ACCEPTANCE_CRITERIA": ["source scope is accurately represented"],
        "DIFF_OR_FILES": [{"path": focused_path, "diff": focused_source}],
        "TESTS": ["focused source excerpt is hash-bound"],
        "EVIDENCE": [],
        "KNOWN_CONSTRAINTS": ["full source is available to other lanes"],
        "OUT_OF_SCOPE": [],
        "FULL_ARTIFACTS": [focused_artifact],
        "PROVENANCE": {
            "repo_or_scope": "fixture",
            "base_revision": "a" * 40,
            "provenance_verified": True,
            "pointer_verified": True,
            "temporary_evidence_pointer": {
                "memory_id": "fixture-memory-id",
                "source_packet_sha256": pointer_sha,
                "packet_sha256": pointer_sha,
                "verified": True,
                "retention_verified": True,
            },
        },
        "SOLID_SNAKE_FOCUS": {
            "schema": MODULE.SOLID_SNAKE_FOCUS_SCHEMA,
            "scopes": [{
                "scope_id": "bridge-identity",
                "intent": "Trace owner and transport identity separation.",
                "excerpts": [{"path": focused_path, "start_line": 1, "end_line": 2}],
            }],
        },
    }
    focused_original["PROVENANCE"]["full_artifacts_transport"] = (
        MODULE.full_artifacts_transport_attestation(focused_original)
    )
    focus_manifest = MODULE._solid_snake_focus_manifest(focused_original)["manifest"]
    full_page = MODULE._source_review_pages_from_artifacts([focused_artifact])[0]
    full_lane = {
        "lane_id": "qwen3_primary_adversarial_checker",
        "dimension": "full source",
        "status": "ok",
        "decision": "no_blocking_defect_found",
        "blocking_findings": 0,
        "route_receipts": [dict(
            _route_receipt("qwen3_primary_adversarial_checker", 0),
            source_page=MODULE.source_page_receipt(full_page),
            source_delivery={
                "transport": "verified_source_page_suffix",
                "complete": True,
                "sha256": full_page["page_sha256_full"],
                "size_bytes": full_page["size_bytes"],
                "page_index": full_page["page_index"],
                "page_count": full_page["page_count"],
                "path": full_page["path"],
                "file_sha256_full": full_page["file_sha256_full"],
                "byte_start": full_page["byte_start"],
                "byte_end": full_page["byte_end"],
            },
        )],
        "source_page_coverage": {
            "coverage_mode": "full_source_pages",
            "expected_page_count": 1,
            "covered_page_indices": [0],
            "expected_route_receipt_count": 1,
            "complete": True,
        },
    }
    focus_receipt = _focused_route_receipt("bridge-identity")
    focused_lane = {
        "lane_id": MODULE.SOLID_SNAKE_LANE_ID,
        "dimension": "hidden path reliability",
        "status": "ok",
        "decision": "no_blocking_defect_found",
        "blocking_findings": 0,
        "route_receipts": [focus_receipt],
        "source_page_coverage": {
            "coverage_mode": "focused_source_excerpts",
            "expected_page_count": 1,
            "covered_page_indices": [],
            "expected_focus_scope_ids": ["bridge-identity"],
            "covered_focus_scope_ids": ["bridge-identity"],
            "focus_manifest_sha256": focus_manifest["manifest_sha256"],
            "local_route_receipts_valid": True,
            "expected_route_receipt_count": 1,
            "complete": True,
        },
    }
    focused_grumpy = MODULE.build_grumpy_packet(
        focused_original,
        [full_lane, focused_lane],
        1_800,
        500,
        120,
        source_page_review_plan=[MODULE.source_page_receipt(full_page)],
    )
    focused_execution = focused_grumpy["GATE_EXECUTION_EVIDENCE"]
    assert focused_execution["all_full_source_pages_covered_by_full_source_lanes"] is True
    assert focused_execution["solid_snake_focus_review_complete"] is True
    assert focused_execution["all_required_review_coverage_complete"] is True
    assert focused_execution["source_page_plan_verified_by_parent"] is False
    assert focused_execution["global_receipt_set_verified_by_parent"] is False
    assert focused_execution["all_global_lane_receipts_present"] is False
    broken_focus_lane = MODULE.deep_copy_json(focused_lane)
    broken_focus_lane["route_receipts"][0]["focus_scope_id"] = "unknown-scope"
    broken_grumpy = MODULE.build_grumpy_packet(
        focused_original,
        [full_lane, broken_focus_lane],
        1_800,
        500,
        120,
        source_page_review_plan=[MODULE.source_page_receipt(full_page)],
    )
    assert broken_grumpy["GATE_EXECUTION_EVIDENCE"]["solid_snake_focus_review_complete"] is False
    assert broken_grumpy["GATE_EXECUTION_EVIDENCE"]["all_required_review_coverage_complete"] is False

    print(f"source-page-coverage: pass ({len(pages)} full-source pages and explicit Solid Snake focus coverage)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
