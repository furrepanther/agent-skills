#!/usr/bin/env python3
"""Regression checks for source-page Grumpy dispatch and route attribution."""

from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path[:0] = [str(ROOT / "bin"), str(ROOT / "lib")]
ENTRYPOINT = ROOT / "bin" / "primus-general-code-review"
loader = importlib.machinery.SourceFileLoader("grumpy_page_dispatch", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)
checker_loader = importlib.machinery.SourceFileLoader(
    "grumpy_page_dispatch_checker", str(ROOT / "bin" / "primus-adversarial-code-checker")
)
checker_spec = importlib.util.spec_from_loader(checker_loader.name, checker_loader)
assert checker_spec is not None and checker_spec.loader is not None
checker = importlib.util.module_from_spec(checker_spec)
sys.modules[checker_loader.name] = checker
checker_loader.exec_module(checker)


def _fixture():
    artifacts = []
    for index in range(88):
        content = f"# candidate {index:03d}\n" + ("x" * 80)
        artifacts.append({
            "path": f"candidate-{index:03d}.py",
            "content": content,
            "file_sha256_full": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "size_bytes": len(content.encode("utf-8")),
        })
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    assert len(pages) == 88
    packets = [{"SOURCE_PAGES": [page], "page_index": page["page_index"]} for page in pages]
    return artifacts, pages, packets


def _run_successfully(command, **_kwargs):
    assert "--local" in command
    def arg(name):
        return Path(command[command.index(name) + 1])

    packet = json.loads(arg("--input").read_text())
    page = packet["SOURCE_PAGES"][0]
    identity = gate.source_page_receipt(page)
    route = {
        "router_url": "http://127.0.0.1:11888/v1",
        "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1",
        "model_alias": gate.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False,
        "direct_backend_used": False,
        "route_evidence_verified": True,
        "route_header_consistent": True,
        "router_input_integrity": "unchunked-v1",
        "request_id": f"request-{page['page_index']}",
        "evidence_ref": f"local-evidence-{page['page_index']}",
        "source_delivery": gate._delivery_from_source_page_identity(identity),
    }
    result = {
        "merge_decision": {"decision": "no_blocking_defect_found"},
        "findings": [],
        "test_assertion_gaps": [],
        "residual_risks": [],
        "prompt_injection_attempts": [],
        "route_evidence": route,
    }
    arg("--output").write_text(json.dumps(result))
    arg("--route-receipt-output").write_text(json.dumps(route))
    return subprocess.CompletedProcess(command, 0, "", "")


def _assert_page_scoped_packets(end_to_end, pages, artifacts, prior_lanes) -> int:
    assert len(end_to_end["packets"]) == len(pages)
    assert all(packet["SOURCE_PAGES"][0]["content"] == page["content"]
               for packet, page in zip(end_to_end["packets"], pages))
    assert all("SOURCE_FILE_SAMPLES" not in packet for packet in end_to_end["packets"])
    assert all(
        packet["SOURCE_DELIVERY"]["changed_path_index_count"] == 88
        and packet["SOURCE_DELIVERY"]["source_file_role"] == "changed"
        and gate._source_paths_from_diff(packet["DIFF_OR_FILES"]) == [artifact["path"] for artifact in artifacts]
        for packet in end_to_end["packets"]
    )
    expected_global_receipts = len(prior_lanes) * len(pages)
    global_manifest_hashes = set()
    for packet, page in zip(end_to_end["packets"], pages):
        evidence = packet["SDLC_REVIEW_EVIDENCE"]
        assert len(evidence["lanes"]) == len(prior_lanes)
        for lane, original_lane in zip(evidence["lanes"], prior_lanes):
            assert lane["lane_id"] == original_lane["lane_id"]
            assert len(lane["route_receipts"]) == 1
            assert lane["route_receipts"][0]["source_page"] == gate.source_page_receipt(page)
            coverage = lane["source_page_coverage"]
            assert coverage["expected_route_receipt_count"] == 1
            assert coverage["global_expected_route_receipt_count"] == len(pages)
            assert coverage["receipt_scope"] == "current_source_page"
        execution = packet["GATE_EXECUTION_EVIDENCE"]
        assert execution["source_page_review_plan"] == [gate.source_page_receipt(page)]
        assert execution["source_page_review_plan_count"] == len(pages)
        assert execution["source_page_review_plan_scope"] == "current_page_with_parent_full_coverage_attestation"
        assert execution["global_expected_route_receipt_count"] == expected_global_receipts
        assert execution["all_global_lane_receipts_present"] is True
        assert len(execution["global_route_receipt_manifest_sha256"]) == 64
        global_manifest_hashes.add(execution["global_route_receipt_manifest_sha256"])
    assert len(global_manifest_hashes) == 1

    missing_page_lane = gate.deep_copy_json(prior_lanes[0])
    missing_page_lane["route_receipts"] = [
        receipt for receipt in missing_page_lane["route_receipts"]
        if receipt.get("source_page") != gate.source_page_receipt(pages[0])
    ]
    try:
        gate.grumpy_lane_results_for_source_page([missing_page_lane], pages[0])
    except ValueError as exc:
        assert "no receipt for the current source page" in str(exc)
    else:
        raise AssertionError("Grumpy accepted a lane with no receipt for the current page")

    # Exercise every generated Grumpy child packet with the exact request
    # builder and local router prompt-budget guard used by the gate.
    capacity_root = {
        "route_mode": "local_router_fail_loud",
        "cloud_fallback_enabled": False,
        "token_policy": {
            "default_completion_profile": "balanced_4k",
            "completion_profiles": {
                "balanced_4k": {
                    "max_completion_tokens": 4096,
                    "min_completion_tokens_after_pressure": 4096,
                    "max_prompt_tokens": 15360,
                    "max_total_tokens": 19456,
                },
            },
        },
        "context_policy": {
            "per_slot_context_tokens": 19456,
            "prompt_char_token_ratio": 3,
            "safe_prompt_chars": 46080,
        },
    }
    saved_probe = checker._probe_local_json
    checker._probe_local_json = lambda _url: {"ok": True, "payload": capacity_root}
    try:
        capacity_tmp = Path("/tmp/grumpy-page-capacity-test")
        capacity_tmp.mkdir(parents=True, exist_ok=True)
        prompt_path = gate.write_compact_grumpy_prompt(capacity_tmp)
        prompt = checker.runtime_prompt_from_doc(prompt_path.read_text(encoding="utf-8"))
        schema = checker.load_json(gate.DEFAULT_GRUMPY_RESPONSE_SCHEMA)
        max_estimated_tokens = 0
        for packet in end_to_end["packets"]:
            packet_id, packet_hash = checker.packet_identity(packet)
            user_content = checker.build_user_content(packet, packet_id, packet_hash)
            payload, _body, mode, _full_size = checker.prepare_local_checker_request(
                model=gate.DEFAULT_GRUMPY_MODEL,
                prompt=prompt,
                user_content=user_content,
                packet=packet,
                temperature=0.0,
                max_tokens=4096,
                response_schema=schema,
            )
            budget = checker.validate_current_router_prompt_budget(
                checker.DEFAULT_ROUTER_BASE, payload
            )
            assert mode == "full" and payload["max_tokens"] == 4096
            max_estimated_tokens = max(max_estimated_tokens, budget["estimated_prompt_tokens"])
    finally:
        checker._probe_local_json = saved_probe
    return max_estimated_tokens


def main() -> int:
    artifacts, pages, packets = _fixture()
    saved = {
        "run": gate.subprocess.run,
        "sequence": gate.validate_source_review_page_sequence,
        "delivery": gate.validate_source_review_page_delivery,
        "chars": gate.checker_user_content_chars,
    }
    try:
        gate.subprocess.run = _run_successfully
        gate.validate_source_review_page_sequence = lambda _pages: []
        gate.validate_source_review_page_delivery = lambda _packet: None
        gate.checker_user_content_chars = lambda _packet: 100
        result = gate.dispatch_grumpy_source_page_reviews(
            packets,
            pages,
            launcher=Path("/local/grumpy"),
            tmp_dir=Path("/tmp/grumpy-page-dispatch-test"),
            raw_dir=Path("/tmp/grumpy-page-dispatch-test/raw"),
            evidence_poll_s=0,
            max_tokens=64,
            max_review_chars=1_000,
            response_schema_file=Path("/local/schema.json"),
            child_args=["--local"],
        )
    finally:
        gate.subprocess.run = saved["run"]
        gate.validate_source_review_page_sequence = saved["sequence"]
        gate.validate_source_review_page_delivery = saved["delivery"]
        gate.checker_user_content_chars = saved["chars"]

    assert result["dispatch_count"] == len(pages)
    assert len(result["route_receipts"]) == len(pages)
    assert len(result["page_reviews"]) == len(pages)
    assert all(gate.local_route_receipt_valid(item) for item in result["route_receipts"])
    aggregate = gate.aggregate_grumpy_page_reviews(pages, artifacts, result["page_reviews"])
    assert aggregate["coverage_complete"] is True
    assert aggregate["decision"] == "no_blocking_defect_found"

    source_pointer = {
        "memory_id": "temporary-source-pointer",
        "source_packet_sha256": "d" * 64,
        "packet_sha256": "d" * 64,
        "verified": True,
        "retention_verified": True,
    }
    original = {
        "TASK": "Exercise end-to-end source-page Grumpy planning and dispatch",
        "ACCEPTANCE_CRITERIA": [{"id": "AC-001", "text": "Every complete source page is reviewed locally."}],
        "DIFF_OR_FILES": [artifact["path"] for artifact in artifacts],
        "TESTS": ["T1|assertion=every source page reaches Grumpy|covers=AC-001|status=PASS"],
        "EVIDENCE": [{
            "id": "ev-1", "criterion_id": "AC-001", "test_or_locus": "test_grumpy_page_dispatch.py",
            "input_boundary": "complete source artifact split into bounded pages",
            "observed_outcome": "all pages receive verified local route receipts",
            "status": "pass", "artifact_ref": "inline:test_grumpy_page_dispatch.py",
        }],
        "KNOWN_CONSTRAINTS": ["Local inference only."],
        "OUT_OF_SCOPE": ["Production changes."],
        "PROVENANCE": {
            "repo_or_scope": "dispatch regression",
            "base_revision": "a" * 40,
            "source_identity": "local regression fixture",
            "observed_at_utc": "2026-12-14T00:00:00Z",
            "artifact_refs": [artifact["path"] for artifact in artifacts],
            "supporting_artifact_refs": [],
            "provenance_verified": True,
            "complete_packet": True,
            "pointer_verified": True,
            "temporary_evidence_pointer": source_pointer,
        },
        "FULL_ARTIFACTS": artifacts,
    }
    original["PROVENANCE"]["full_artifacts_transport"] = gate.full_artifacts_transport_attestation(original)
    prior_lanes = []
    for lane_number in range(3):
        lane_id = f"sdlc-test-{lane_number}"
        prior_receipts = []
        for page in pages:
            identity = gate.source_page_receipt(page)
            route = {
                "router_url": "http://127.0.0.1:11888/v1",
                "adapter_id": "primus-inference-router",
                "adapter_version": "router-contract-v1",
                "model_alias": gate.DEFAULT_GRUMPY_MODEL,
                "cloud_used": False,
                "direct_backend_used": False,
                "route_evidence_verified": True,
                "route_header_consistent": True,
                "router_input_integrity": "unchunked-v1",
                "request_id": f"prior-{lane_number}-{page['page_index']}",
                "evidence_ref": f"prior-evidence-{lane_number}-{page['page_index']}",
                "source_delivery": gate._delivery_from_source_page_identity(identity),
            }
            receipt = gate.compact_route_receipt({"route_evidence": route}, lane_id=lane_id)
            receipt["source_page"] = identity
            prior_receipts.append(receipt)
        prior_lanes.append({
            "lane_id": lane_id,
            "dimension": "source delivery",
            "status": "ok",
            "decision": "no_blocking_defect_found",
            "blocking_findings": 0,
            "source_page_coverage": {
                "complete": True,
                "expected_page_count": len(pages),
                "covered_page_indices": list(range(len(pages))),
                "expected_route_receipt_count": len(prior_receipts),
            },
            "route_receipts": prior_receipts,
            "findings_summary": [],
            "reviewer_findings": [],
            "repair": {"attempts": 0, "final_status": "not_needed"},
        })
    gate.subprocess.run = _run_successfully
    try:
        end_to_end = gate.run_grumpy_source_page_reviews(
            original,
            prior_lanes,
            pages,
            requested_budget=56_000,
            max_diff_chars=8_000,
            max_tests_chars=1_000,
            max_constraints_chars=500,
            pointer_already_verified=True,
            verified_source_packet_sha256="d" * 64,
            launcher=Path("/local/grumpy"),
            tmp_dir=Path("/tmp/grumpy-page-planning-test"),
            raw_dir=Path("/tmp/grumpy-page-planning-test/raw"),
            evidence_poll_s=0,
            max_tokens=64,
            response_schema_file=Path("/local/schema.json"),
            child_args=["--local"],
        )
    finally:
        gate.subprocess.run = saved["run"]
    assert end_to_end["aggregate"]["coverage_complete"] is True
    assert end_to_end["aggregate"]["decision"] == "no_blocking_defect_found"
    max_estimated_tokens = _assert_page_scoped_packets(end_to_end, pages, artifacts, prior_lanes)

    # A launcher failure is captured as a failed page receipt and stops further
    # calls; it cannot disappear into a successful partial aggregate.
    gate.subprocess.run = lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("launcher missing"))
    gate.validate_source_review_page_sequence = lambda _pages: []
    gate.validate_source_review_page_delivery = lambda _packet: None
    gate.checker_user_content_chars = lambda _packet: 100
    try:
        failed = gate.dispatch_grumpy_source_page_reviews(
            packets,
            pages,
            launcher=Path("/local/missing-grumpy"),
            tmp_dir=Path("/tmp/grumpy-page-dispatch-test-failure"),
            raw_dir=Path("/tmp/grumpy-page-dispatch-test-failure/raw"),
            evidence_poll_s=0,
            max_tokens=64,
            max_review_chars=1_000,
            response_schema_file=Path("/local/schema.json"),
            child_args=["--local"],
        )
    finally:
        gate.subprocess.run = saved["run"]
        gate.validate_source_review_page_sequence = saved["sequence"]
        gate.validate_source_review_page_delivery = saved["delivery"]
        gate.checker_user_content_chars = saved["chars"]
    assert failed["dispatch_count"] == 1
    assert failed["page_reviews"][0]["exit_code"] == 127
    assert "launcher missing" in failed["page_reviews"][0]["parse_error"]
    failed_aggregate = gate.aggregate_grumpy_page_reviews(pages, artifacts, failed["page_reviews"])
    assert failed_aggregate["coverage_complete"] is False

    print(
        f"grumpy-page-dispatch: pass ({len(pages)} pages; 3-lane receipts page-scoped; "
        f"balanced_4k max estimated prompt {max_estimated_tokens} tokens)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
