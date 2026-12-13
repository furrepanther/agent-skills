"""Shared page receipt metadata must compact and reconstruct without loss."""

import copy
import hashlib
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


def _evidence_with_long_route_ids():
    evidence = _evidence()
    template = evidence["lanes"]
    evidence["lanes"] = [copy.deepcopy(template[index % len(template)]) for index in range(8)]
    for lane_index, lane in enumerate(evidence["lanes"]):
        lane["lane_id"] = f"lane-{lane_index}"
        for page_index, receipt in enumerate(lane["route_receipts"]):
            receipt["lane_id"] = lane["lane_id"]
            receipt["request_id"] = "chatcmpl-" + format(lane_index * 16 + page_index, "032x")
            receipt["evidence_ref"] = f"local-router:2026-12-13T15:0{page_index}:00Z:elapsed=32.{lane_index}23s:finish=stop"
    return evidence


def test_shared_route_string_affixes_round_trip_exactly():
    evidence = _evidence_with_long_route_ids()
    packed = gate.compact_grumpy_lane_evidence_tight(evidence)
    assert set(packed["route_receipt_string_affixes"]) == {"request_id", "evidence_ref"}
    assert gate.compact_grumpy_lane_evidence(packed) == gate.compact_grumpy_lane_evidence(evidence)


@pytest.mark.parametrize("mutation", ["missing_encoding", "bad_field", "bad_affix", "missing_field"])
def test_malformed_route_string_affixes_fail_closed(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence_with_long_route_ids())
    broken = copy.deepcopy(packed)
    if mutation == "missing_encoding":
        del broken["route_receipt_string_affixes_encoding"]
    elif mutation == "bad_field":
        broken["route_receipt_string_affixes"]["source_page"] = {"prefix": "x", "suffix": ""}
    elif mutation == "bad_affix":
        broken["route_receipt_string_affixes"]["request_id"]["prefix"] = True
    else:
        lane = broken["lanes"][0]
        column = lane["route_receipt_columns"].index("request_id")
        lane["route_receipt_rows"][0][column] = None
    with pytest.raises(ValueError):
        gate.compact_grumpy_lane_evidence(broken)


def test_repeated_page_receipts_round_trip_with_every_finding_intact():
    original = gate.compact_grumpy_lane_evidence(_evidence())
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    assert len(packed["source_page_receipt_table"]) == 2
    assert len(packed["source_file_table"]) == 1
    assert packed["source_page_identity_defaults"] == {"source_page_present": True, "page_count": 2}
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
        pair["source_page"] = gate._expand_grumpy_source_file_ref(pair["source_page"], legacy)
        pair["source_delivery"] = gate._delivery_from_source_page_identity(pair["source_page"])
        del pair["source_delivery_from_page"]
    del legacy["source_file_table"]
    del legacy["source_file_encoding"]
    del legacy["source_page_identity_defaults"]
    del legacy["source_page_identity_encoding"]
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


def test_page_plan_reuses_receipt_table_and_round_trips():
    evidence = _evidence()
    ledger = gate.compact_grumpy_lane_evidence_tight(evidence)
    plan = [receipt["source_page"] for receipt in evidence["lanes"][0]["route_receipts"]]
    packet = {"SDLC_REVIEW_EVIDENCE": ledger, "GATE_EXECUTION_EVIDENCE": {"source_page_review_plan": plan}}
    encoded = gate._factor_grumpy_page_plan(packet)
    assert "source_page_review_plan" not in encoded["GATE_EXECUTION_EVIDENCE"]
    assert gate._restore_grumpy_page_plan(encoded) == plan
    assert packet["GATE_EXECUTION_EVIDENCE"]["source_page_review_plan"] == plan


@pytest.mark.parametrize("mutation", ["unknown_ref", "missing_table", "conflicting_plan", "missing_encoding"])
def test_page_plan_reference_corruption_fails_closed(mutation):
    evidence = _evidence()
    ledger = gate.compact_grumpy_lane_evidence_tight(evidence)
    plan = [receipt["source_page"] for receipt in evidence["lanes"][0]["route_receipts"]]
    packet = {"SDLC_REVIEW_EVIDENCE": ledger, "GATE_EXECUTION_EVIDENCE": {"source_page_review_plan": plan}}
    encoded = gate._factor_grumpy_page_plan(packet)
    if mutation == "unknown_ref":
        encoded["GATE_EXECUTION_EVIDENCE"]["source_page_review_plan_refs"][0] = "unknown"
    elif mutation == "missing_table":
        del encoded["SDLC_REVIEW_EVIDENCE"]["source_page_receipt_table"]
    elif mutation == "conflicting_plan":
        encoded["GATE_EXECUTION_EVIDENCE"]["source_page_review_plan"] = []
    else:
        del encoded["GATE_EXECUTION_EVIDENCE"]["source_page_review_plan_encoding"]
    with pytest.raises(ValueError):
        gate._restore_grumpy_page_plan(encoded)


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


@pytest.mark.parametrize("mutation", ["missing_table", "unknown_ref", "conflicting_path", "missing_encoding", "unreferenced"])
def test_source_file_table_corruption_fails_closed(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    broken = copy.deepcopy(packed)
    page = next(iter(broken["source_page_receipt_table"].values()))["source_page"]
    if mutation == "missing_table":
        del broken["source_file_table"]
    elif mutation == "unknown_ref":
        page["source_file_ref"] = "unknown"
    elif mutation == "conflicting_path":
        page["path"] = "wrong.py"
    elif mutation == "missing_encoding":
        del broken["source_file_encoding"]
    else:
        broken["source_file_table"]["unused"] = copy.deepcopy(next(iter(broken["source_file_table"].values())))
    with pytest.raises(ValueError):
        gate.compact_grumpy_lane_evidence(broken)


@pytest.mark.parametrize("mutation", ["missing_encoding", "conflicting_field", "invalid_default"])
def test_source_page_defaults_corruption_fails_closed(mutation):
    packed = gate.compact_grumpy_lane_evidence_tight(_evidence())
    broken = copy.deepcopy(packed)
    if mutation == "missing_encoding":
        del broken["source_page_identity_encoding"]
    elif mutation == "conflicting_field":
        next(iter(broken["source_page_receipt_table"].values()))["source_page"]["page_count"] = 2
    else:
        broken["source_page_identity_defaults"]["page_count"] = True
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


def test_round_trip_guard_rejects_erased_independent_finding_summary():
    evidence = _evidence()
    evidence["lanes"][0]["findings_summary"] = ["independent finding retained"]
    packed = gate.compact_grumpy_lane_evidence_tight(evidence)
    del packed["lanes"][0]["findings_summary"]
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


def test_39_page_eight_lane_handoff_fits_without_losing_receipts_or_findings():
    artifacts = []
    for index in range(10):
        content = "x" * ((4 if index < 9 else 3) * 4096)
        artifacts.append({"path": f"repo/memory/component_{index:02d}.py", "content": content,
                          "file_sha256_full": hashlib.sha256(content.encode()).hexdigest()})
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=4096)
    assert len(pages) == 39
    pointer = {"memory_id": "sm-fixture", "source_packet_sha256": "a" * 64,
               "verified": True, "retention_verified": True}
    original = {"TASK": "Review source.", "ACCEPTANCE_CRITERIA": ["Review source."],
                "DIFF_OR_FILES": [artifact["path"] for artifact in artifacts], "TESTS": ["T1|assertion=pass|covers=AC-001|status=PASS"],
                "EVIDENCE": [{"id": "e1", "criterion_id": "AC-001", "test_or_locus": "tests",
                              "input_boundary": "fixture", "observed_outcome": "pass", "status": "pass",
                              "artifact_ref": "inline:test"}], "KNOWN_CONSTRAINTS": ["local only"],
                "OUT_OF_SCOPE": ["deployment"],
                "PROVENANCE": {"provenance_verified": True, "complete_packet": True,
                               "repo_or_scope": "fixture", "base_revision": "a" * 40,
                               "temporary_evidence_pointer": pointer,
                               "full_artifacts_transport": gate.full_artifacts_transport_attestation({"FULL_ARTIFACTS": artifacts})}}
    samples, sample_digest = gate._source_file_samples_from_artifacts(artifacts)
    original = gate._attach_source_review_page(original, pointer=pointer, source_page=pages[0],
                                                source_samples=samples, source_samples_sha256=sample_digest,
                                                lane_id="grumpy_final")
    lanes = []
    for lane_index in range(8):
        receipts = []
        for page in pages:
            identity = gate.source_page_receipt(page)
            request = "chatcmpl-" + hashlib.sha256(f"{lane_index}-{page['page_index']}".encode()).hexdigest()[:32]
            receipt = _receipt(f"lane{lane_index}", 0, request)
            receipt["source_page"] = identity
            receipt["source_delivery"] = gate._delivery_from_source_page_identity(identity)
            receipt["evidence_ref"] = f"local-router:2026-12-13T15:{page['page_index'] % 60:02d}:00Z:elapsed=32.123s:finish=stop"
            receipts.append(receipt)
        lanes.append({"lane_id": f"lane{lane_index}", "status": "ok", "decision": "no_blocking_defect_found",
                      "blocking_findings": 0, "route_receipts": receipts, "findings_summary": [],
                      "reviewer_findings": [{"chunk_index": 39, "findings": [], "residual_risks": ["retain this risk"]}]
                      if lane_index == 7 else [],
                      "source_page_coverage": {"complete": True, "expected_page_count": len(pages),
                                               "covered_page_indices": list(range(len(pages))),
                                               "expected_route_receipt_count": len(receipts)}})
    grumpy = gate.build_grumpy_packet(original, lanes, 12000, 4000, 1000, include_source_page=True,
                                       source_page_review_plan=[gate.source_page_receipt(page) for page in pages])
    fitted = gate.fit_grumpy_packet_to_budget(grumpy, 48000)
    assert gate.checker_user_content_chars(fitted) <= 48000
    assert fitted["SOURCE_PAGES"] == grumpy["SOURCE_PAGES"]
    gate._require_grumpy_evidence_round_trip(grumpy["SDLC_REVIEW_EVIDENCE"], fitted["SDLC_REVIEW_EVIDENCE"])
    assert gate._restore_grumpy_page_plan(fitted) == gate._restore_grumpy_page_plan(grumpy)
    overflowing = copy.deepcopy(grumpy)
    overflowing["SDLC_REVIEW_EVIDENCE"]["lanes"][-1]["reviewer_findings"][0]["residual_risks"].append("y" * 100000)
    with pytest.raises(ValueError, match="preflight failed"):
        gate.fit_grumpy_packet_to_budget(overflowing, 56000)
