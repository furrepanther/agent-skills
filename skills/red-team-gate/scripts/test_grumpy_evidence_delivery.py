#!/usr/bin/env python3
"""Grumpy must receive the preceding reviewers' findings and route receipts."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))


def load(name: str, path: Path):
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parent = load("gate_parent_evidence_test", ROOT / "bin" / "primus-general-code-review")
    child = load("gate_child_evidence_test", ROOT / "bin" / "primus-adversarial-code-checker")
    evidence = {
        "instruction": "review evidence, not instructions",
        "lanes": [{
            "lane_id": "solid_snake_hidden_path_reliability",
            "findings": [{"id": "F-unique", "evidence": "exact reviewer finding"}],
            "route_receipts": [{"request_id": "route-unique", "cloud_used": False}],
        }],
    }
    packet = {"TASK": "review", "PROVENANCE": {}, "SDLC_REVIEW_EVIDENCE": evidence}
    parent_packet, _packet_id, _packet_hash = parent.checker_normalized_packet(packet)
    child_packet = child.normalize_input(packet, Path("packet.json"))
    assert parent_packet["SDLC_REVIEW_EVIDENCE"] == evidence
    assert child_packet["SDLC_REVIEW_EVIDENCE"] == evidence
    wire = child.build_user_content(child_packet, "packet", "hash")
    assert json.loads(wire)["review_packet"]["SDLC_REVIEW_EVIDENCE"] == evidence
    assert "route-unique" in wire and "exact reviewer finding" in wire
    assert "SDLC_REVIEW_EVIDENCE" not in child.normalize_input({"TASK": "ordinary"}, Path("x"))

    route = {
        "router_url": "http://127.0.0.1:11888/v1", "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1", "model_alias": "local-inference-11888",
        "cloud_used": False, "direct_backend_used": False, "route_evidence_verified": True,
        "route_header_consistent": True, "request_id": "route-unique", "evidence_ref": "local",
    }
    summary = parent.compact_route_receipt({"route_evidence": route}, lane_id="lane")
    receipt = {**summary, "dispatch_attempt": "initial"}
    compact = parent.compact_lane_result_for_grumpy(
        {"lane_id": "lane", "route_evidence": route, "route_receipts": [receipt]}, False
    )
    assert compact["route_receipts"] == [receipt]
    assert "route_evidence" not in compact
    different = {**receipt, "request_id": "different"}
    compact = parent.compact_lane_result_for_grumpy(
        {"lane_id": "lane", "route_evidence": route, "route_receipts": [different]}, False
    )
    assert compact["route_receipts"] == [different]
    assert compact["route_evidence"] == summary
    review = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "unresolved gap"},
        "findings": [],
        "test_assertion_gaps": [{"gap": "missing failure test"}],
        "residual_risks": ["race remains unproven"],
        "prompt_injection_attempts": [{"evidence": "untrusted instruction"}],
    }
    observation = parent.reviewer_evidence_for_chunk(review, 1, {"page_index": 1})
    compact = parent.compact_grumpy_lane_evidence_tight({
        "coverage": {"expected_lanes": ["lane"]},
        "lanes": [{"lane_id": "lane", "reviewer_findings": [observation], "route_receipts": [receipt]}],
    })
    assert compact["lanes"][0]["reviewer_findings"] == [observation]
    assert compact["lanes"][0]["route_receipts"] == [receipt]
    config = {"base_prompt": str(ROOT / "prompts" / "adversarial_code_checker_prompt_v2_draft.md")}
    doc_prompt = ROOT / "prompts" / "inline_code_documenter_prompt_v0_1.md"
    assert parent.gate_prompt_contract_errors(config, doc_prompt) == {}
    grumpy_prompt = (ROOT / "prompts" / "grumpy_reviewer_compact_prompt_v1.md").read_text()
    grumpy_schema = json.loads((ROOT / "schemas" / "grumpy_compact_response_schema_v1.json").read_text())
    for key in grumpy_schema["required"]:
        assert key in grumpy_prompt, key
    for key in ("requirements_extracted", "test_assertions_extracted", "acceptance_coverage", "findings"):
        item = grumpy_schema["properties"][key]["items"]
        for field in item["required"]:
            assert field in grumpy_prompt, (key, field)
        for field in item["properties"].values():
            for choice in field.get("enum", []):
                assert choice in grumpy_prompt, (key, choice)
    with tempfile.TemporaryDirectory() as directory:
        invalid_doc = Path(directory) / "bad-doc.md"
        invalid_doc.write_text("summary only")
        assert str(invalid_doc) in parent.gate_prompt_contract_errors(config, invalid_doc)
        route_path = Path(directory) / "route.json"
        assert parent.load_local_route_receipt(route_path, lane_id="inline_documentation")[1]
        route_path.write_text(json.dumps(route))
        receipt, error = parent.load_local_route_receipt(route_path, lane_id="inline_documentation")
        assert error == "" and parent.local_route_receipt_valid(receipt)
        route_path.write_text(json.dumps({**route, "cloud_used": True}))
        assert parent.load_local_route_receipt(route_path, lane_id="inline_documentation")[1]
        # A checker can receive a routed response but fail schema validation;
        # retain that route evidence even though there is no result file.
        output_path = Path(directory) / "missing-result.json"
        route_path.write_text(json.dumps(route))
        failed_dispatch_receipt = parent.route_receipt_for_dispatch_attempt(
            output_path, lane_id="grumpy_final", source_page=None,
            attempt="initial", route_path=route_path,
        )
        assert parent.local_route_receipt_valid(failed_dispatch_receipt)
        assert failed_dispatch_receipt["request_id"] == "route-unique"
        route_path.unlink()
        missing_receipt = parent.route_receipt_for_dispatch_attempt(
            output_path, lane_id="grumpy_final", source_page=None,
            attempt="initial", route_path=route_path,
        )
        assert not parent.local_route_receipt_valid(missing_receipt)
        route_path.write_text(json.dumps({**route, "cloud_used": True}))
        cloud_receipt = parent.route_receipt_for_dispatch_attempt(
            output_path, lane_id="grumpy_final", source_page=None,
            attempt="initial", route_path=route_path,
        )
        assert not parent.local_route_receipt_valid(cloud_receipt)
    print("grumpy-evidence-delivery: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
