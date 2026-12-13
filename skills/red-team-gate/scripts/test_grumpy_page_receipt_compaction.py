"""Shared page receipt metadata must compact and reconstruct without loss."""

import copy
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
loader = importlib.machinery.SourceFileLoader("grumpy_page_receipt_compaction", str(ROOT / "bin" / "primus-general-code-review"))
spec = importlib.util.spec_from_loader(loader.name, loader)
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)


def _receipt(lane, page, request):
    digest = ("a" if page == 0 else "b") * 64
    identity = {"source_page_present": True, "page_index": page, "page_count": 2,
                "path": "repo/source.py", "file_sha256_full": "c" * 64,
                "byte_start": page * 256, "byte_end": (page + 1) * 256,
                "size_bytes": 256, "page_sha256_full": digest}
    delivery = {"transport": "verified_source_page_suffix", "sha256": digest, "size_bytes": 256,
                "complete": True, "page_index": page, "page_count": 2, "path": identity["path"],
                "file_sha256_full": identity["file_sha256_full"], "byte_start": identity["byte_start"],
                "byte_end": identity["byte_end"]}
    return {"lane_id": lane, "router_url": "http://127.0.0.1:11888/v1", "adapter_id": "primus-inference-router",
            "adapter_version": "router-contract-v1", "model_alias": gate.DEFAULT_GRUMPY_MODEL,
            "cloud_used": False, "direct_backend_used": False, "route_evidence_verified": True,
            "route_header_consistent": True, "request_id": request, "evidence_ref": f"evidence-{request}",
            "route_evidence_present": True, "source_page": identity, "source_delivery": delivery}


def _evidence():
    return {"coverage": {"expected_count": 2}, "lanes": [
        {"lane_id": lane, "status": "ok", "decision": "no_blocking_defect_found", "blocking_findings": 0,
         "route_receipts": [_receipt(lane, 0, f"{lane}-0"), _receipt(lane, 1, f"{lane}-1")],
         "reviewer_findings": [{"chunk_index": 1, "findings": [], "residual_risks": ["preserve this"]}]}
        for lane in ("alpha", "beta")
    ]}


def test_repeated_page_receipts_round_trip_with_every_finding_intact():
    original = gate.compact_grumpy_lane_evidence(_evidence())
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    assert len(packed["source_page_receipt_table"]) == 2
    assert all("source_page_receipt_ref" in receipt for lane in packed["lanes"] for receipt in lane["route_receipts"])
    assert gate.compact_grumpy_lane_evidence(packed) == original


@pytest.mark.parametrize("mutation", ["unknown_ref", "conflict", "unreferenced", "bad_table", "missing_table"])
def test_ambiguous_or_incomplete_page_receipt_tables_fail_closed(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    broken = copy.deepcopy(packed)
    receipt = broken["lanes"][0]["route_receipts"][0]
    if mutation == "unknown_ref":
        receipt["source_page_receipt_ref"] = "missing"
    elif mutation == "conflict":
        receipt["source_page"] = {"source_page_present": False}
    elif mutation == "unreferenced":
        broken["source_page_receipt_table"]["unused"] = copy.deepcopy(next(iter(broken["source_page_receipt_table"].values())))
    elif mutation == "bad_table":
        broken["source_page_receipt_table"] = []
    else:
        del broken["source_page_receipt_table"]
    with pytest.raises(ValueError):
        gate.compact_grumpy_lane_evidence(broken)


def test_unique_and_partial_receipts_are_preserved_without_inventing_a_pair():
    evidence = _evidence()
    for lane in evidence["lanes"]:
        lane["route_receipts"][0]["source_delivery"]["extra"] = lane["lane_id"]
        del lane["route_receipts"][1]["source_delivery"]
    original = gate.compact_grumpy_lane_evidence(evidence)
    packed = gate.compact_grumpy_lane_evidence_tight(evidence)
    assert gate.compact_grumpy_lane_evidence(packed) == original
