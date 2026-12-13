"""Shared page receipt metadata must compact and reconstruct without loss."""

import copy
import importlib.machinery
import importlib.util
import json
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
checker_loader = importlib.machinery.SourceFileLoader("grumpy_page_receipt_child", str(ROOT / "bin" / "primus-adversarial-code-checker"))
checker_spec = importlib.util.spec_from_loader(checker_loader.name, checker_loader)
checker = importlib.util.module_from_spec(checker_spec)
sys.modules[checker_loader.name] = checker
checker_loader.exec_module(checker)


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
    assert all(pair.get("source_delivery_from_page") is True for pair in packed["source_page_receipt_table"].values())
    assert all("source_page_receipt_ref" in lane["route_receipt_columns"] for lane in packed["lanes"])
    assert gate.compact_grumpy_lane_evidence(packed) == original


@pytest.mark.parametrize("mutation", ["unknown_ref", "conflict", "unreferenced", "bad_table", "missing_table", "missing_encoding"])
def test_ambiguous_or_incomplete_page_receipt_tables_fail_closed(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    broken = copy.deepcopy(packed)
    lane = broken["lanes"][0]
    columns, rows = lane["route_receipt_columns"], lane["route_receipt_rows"]
    if mutation == "unknown_ref":
        rows[0][columns.index("source_page_receipt_ref")] = "missing"
    elif mutation == "conflict":
        columns.append("source_page")
        for row in rows:
            row.append({"source_page_present": False})
    elif mutation == "unreferenced":
        broken["source_page_receipt_table"]["unused"] = copy.deepcopy(next(iter(broken["source_page_receipt_table"].values())))
    elif mutation == "bad_table":
        broken["source_page_receipt_table"] = []
    elif mutation == "missing_table":
        del broken["source_page_receipt_table"]
    else:
        del broken["source_page_receipt_encoding"]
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


def test_noncanonical_delivery_is_stored_verbatim_instead_of_derived():
    evidence = _evidence()
    for lane in evidence["lanes"]:
        lane["route_receipts"][0]["source_delivery"]["extra"] = "preserve-me"
    original = gate.compact_grumpy_lane_evidence(evidence)
    packed = gate.compact_grumpy_lane_evidence_tight(evidence)
    assert any("source_delivery" in pair for pair in packed["source_page_receipt_table"].values())
    assert gate.compact_grumpy_lane_evidence(packed) == original


def test_legacy_full_receipt_table_remains_decodable():
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    legacy = copy.deepcopy(packed)
    for pair in legacy["source_page_receipt_table"].values():
        pair["source_delivery"] = gate._delivery_from_source_page_identity(pair["source_page"])
        del pair["source_delivery_from_page"]
    legacy["source_page_receipt_encoding"] = gate.GRUMPY_PAGE_RECEIPT_ENCODING_LEGACY
    assert gate.compact_grumpy_lane_evidence(legacy) == gate.compact_grumpy_lane_evidence(_evidence())


def test_factored_receipt_ledger_survives_the_actual_checker_wire():
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    packet = {"TASK": "Review source.", "ACCEPTANCE_CRITERIA": ["Preserve evidence."],
              "DIFF_OR_FILES": "+ source", "TESTS": ["T1"], "EVIDENCE": ["fixture"],
              "KNOWN_CONSTRAINTS": ["local"], "OUT_OF_SCOPE": ["deployment"],
              "PROVENANCE": {}, "SDLC_REVIEW_EVIDENCE": packed}
    normalized = checker.normalize_input(packet, Path("fixture"))
    packet_id, digest = checker.packet_identity(normalized)
    wire = json.loads(checker.build_user_content(normalized, packet_id, digest))
    delivered = wire["review_packet"]["SDLC_REVIEW_EVIDENCE"]
    assert delivered == packed
    assert gate.compact_grumpy_lane_evidence(delivered) == gate.compact_grumpy_lane_evidence(_evidence())


@pytest.mark.parametrize("mutation", ["false_flag", "conflicting_delivery", "bad_page"])
def test_derived_receipt_table_rejects_invalid_or_ambiguous_entries(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    broken = copy.deepcopy(packed)
    pair = next(iter(broken["source_page_receipt_table"].values()))
    if mutation == "false_flag":
        pair["source_delivery_from_page"] = False
    elif mutation == "conflicting_delivery":
        pair["source_delivery"] = {"complete": True}
    else:
        pair["source_page"]["size_bytes"] = True
    with pytest.raises(ValueError):
        gate.compact_grumpy_lane_evidence(broken)


def test_uniform_receipt_rows_round_trip_without_repeated_field_names():
    original = gate.compact_grumpy_lane_evidence(_evidence())
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    for lane in packed["lanes"]:
        assert "route_receipts" not in lane
        assert len(lane["route_receipt_rows"]) == 2
        assert len(lane["route_receipt_columns"]) == len(lane["route_receipt_rows"][0])
    assert gate.compact_grumpy_lane_evidence(packed) == original


def test_round_trip_guard_rejects_swapped_page_receipt_assignments():
    evidence = _evidence()
    packed = gate.compact_grumpy_lane_evidence_tight(evidence)
    lane = packed["lanes"][0]
    ref_column = lane["route_receipt_columns"].index("source_page_receipt_ref")
    lane["route_receipt_rows"][0][ref_column], lane["route_receipt_rows"][1][ref_column] = (
        lane["route_receipt_rows"][1][ref_column], lane["route_receipt_rows"][0][ref_column])
    with pytest.raises(ValueError, match="receipt"):
        gate._require_grumpy_evidence_round_trip(evidence, packed)


def test_round_trip_guard_rejects_erased_reviewer_risk():
    evidence = _evidence()
    packed = gate.compact_grumpy_lane_evidence_tight(evidence)
    packed["lanes"][0]["reviewer_findings"][0]["residual_risks"] = []
    with pytest.raises(ValueError, match="finding"):
        gate._require_grumpy_evidence_round_trip(evidence, packed)


@pytest.mark.parametrize("mutation", ["duplicate_column", "short_row", "conflict", "missing_columns", "missing_encoding"])
def test_malformed_receipt_row_encoding_fails_closed(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    broken = copy.deepcopy(packed)
    lane = broken["lanes"][0]
    if mutation == "duplicate_column":
        lane["route_receipt_columns"].append(lane["route_receipt_columns"][0])
    elif mutation == "short_row":
        lane["route_receipt_rows"][0].pop()
    elif mutation == "conflict":
        lane["route_receipts"] = []
    elif mutation == "missing_columns":
        del lane["route_receipt_columns"]
    else:
        del broken["route_receipt_rows_encoding"]
    with pytest.raises(ValueError):
        gate.compact_grumpy_lane_evidence(broken)
