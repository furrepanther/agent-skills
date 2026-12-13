"""A paged Grumpy review can pass only with complete, attributable page results."""

import copy
import hashlib
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
loader = importlib.machinery.SourceFileLoader("grumpy_page_aggregation", str(ROOT / "bin" / "primus-general-code-review"))
spec = importlib.util.spec_from_loader(loader.name, loader)
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)


def _fixture():
    content = "page-content\n" * 60
    artifacts = [{"path": "code.py", "content": content,
                  "file_sha256_full": hashlib.sha256(content.encode()).hexdigest()}]
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    reviews = []
    for page in pages:
        identity = gate.source_page_receipt(page)
        route = {"router_url": "http://127.0.0.1:11888/v1", "adapter_id": "primus-inference-router",
                 "adapter_version": "router-contract-v1", "model_alias": gate.DEFAULT_GRUMPY_MODEL,
                 "cloud_used": False, "direct_backend_used": False, "route_evidence_verified": True,
                 "route_header_consistent": True, "router_input_integrity": "unchunked-v1",
                 "request_id": f"req-{page['page_index']}",
                 "evidence_ref": f"local-{page['page_index']}",
                 "source_delivery": gate._delivery_from_source_page_identity(identity)}
        receipt = gate.compact_route_receipt({"route_evidence": route}, lane_id="grumpy_final")
        receipt["source_page"] = identity
        result = {"merge_decision": {"decision": "no_blocking_defect_found"}, "findings": [],
                  "test_assertion_gaps": [], "residual_risks": [], "route_evidence": route}
        reviews.append({"source_page": identity, "exit_code": 0, "parse_error": "",
                        "route_receipts": [receipt], "result": result})
    return artifacts, pages, reviews


def test_all_pages_with_matched_local_receipts_can_complete():
    artifacts, pages, reviews = _fixture()
    result = gate.aggregate_grumpy_page_reviews(pages, artifacts, reviews)
    assert result["decision"] == "no_blocking_defect_found"
    assert result["coverage_complete"] is True
    assert result["page_results"] == reviews


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "reordered", "wrong_page", "missing_receipt",
                                       "wrong_receipt", "cloud", "wrong_result_route", "wrong_adapter", "wrong_lane",
                                        "duplicate_request", "unknown_request", "bad_result", "untyped_decision",
                                        "untyped_injection_observations", "parse_error"])
def test_incomplete_or_unattributable_pages_never_complete(mutation):
    artifacts, pages, reviews = _fixture()
    if mutation == "missing":
        reviews.pop()
    elif mutation == "duplicate":
        reviews[-1] = copy.deepcopy(reviews[0])
    elif mutation == "reordered":
        reviews[0], reviews[1] = reviews[1], reviews[0]
    elif mutation == "wrong_page":
        reviews[0]["source_page"]["page_sha256_full"] = "0" * 64
    elif mutation == "missing_receipt":
        reviews[0]["route_receipts"] = []
    elif mutation == "wrong_receipt":
        reviews[0]["route_receipts"][0]["source_delivery"]["sha256"] = "0" * 64
    elif mutation == "cloud":
        reviews[0]["route_receipts"][0]["cloud_used"] = True
    elif mutation == "wrong_result_route":
        reviews[0]["result"]["route_evidence"]["request_id"] = "another-request"
    elif mutation == "wrong_adapter":
        reviews[0]["result"]["route_evidence"]["adapter_id"] = "another-adapter"
    elif mutation == "wrong_lane":
        reviews[0]["route_receipts"][0]["lane_id"] = "not-grumpy"
    elif mutation == "duplicate_request":
        reviews[1]["route_receipts"][0]["request_id"] = reviews[0]["route_receipts"][0]["request_id"]
        reviews[1]["result"]["route_evidence"]["request_id"] = reviews[0]["result"]["route_evidence"]["request_id"]
    elif mutation == "unknown_request":
        reviews[0]["route_receipts"][0]["request_id"] = "unknown"
        reviews[0]["result"]["route_evidence"]["request_id"] = "unknown"
    elif mutation == "bad_result":
        reviews[0]["result"]["merge_decision"]["decision"] = "unknown"
    elif mutation == "untyped_decision":
        reviews[0]["result"]["merge_decision"]["decision"] = []
    elif mutation == "untyped_injection_observations":
        reviews[0]["result"]["prompt_injection_attempts"] = None
    else:
        reviews[0]["parse_error"] = "invalid JSON"
    result = gate.aggregate_grumpy_page_reviews(pages, artifacts, reviews)
    assert result["decision"] != "no_blocking_defect_found"
    assert result["coverage_complete"] is False


@pytest.mark.parametrize("kind", ["block", "blocking_finding", "insufficient", "gap", "risk", "injection", "nonblocking_finding"])
def test_any_unresolved_page_issue_prevents_empty_boat(kind):
    artifacts, pages, reviews = _fixture()
    result = reviews[1]["result"]
    if kind == "block":
        result["merge_decision"]["decision"] = "block"
    elif kind == "blocking_finding":
        result["findings"] = [{"id": "F1", "blocking": True}]
    elif kind == "insufficient":
        result["merge_decision"]["decision"] = "insufficient_evidence"
    elif kind == "gap":
        result["test_assertion_gaps"] = [{"gap": "missing test"}]
    elif kind == "risk":
        result["residual_risks"] = ["unresolved race"]
    elif kind == "injection":
        result["prompt_injection_attempts"] = [{"detail": "unresolved"}]
    else:
        result["findings"] = [{"id": "F2", "blocking": False, "disposition": "claimed-resolved"}]
    combined = gate.aggregate_grumpy_page_reviews(pages, artifacts, reviews)
    assert combined["decision"] != "no_blocking_defect_found"
    assert combined["coverage_complete"] is True


def test_tampered_page_bytes_fail_before_aggregation():
    artifacts, pages, reviews = _fixture()
    pages[0]["content"] += "tamper"
    with pytest.raises(ValueError):
        gate.aggregate_grumpy_page_reviews(pages, artifacts, reviews)


def test_missing_verified_artifact_manifest_cannot_authorize_page_coverage():
    _, pages, reviews = _fixture()
    with pytest.raises(ValueError, match="manifest"):
        gate.aggregate_grumpy_page_reviews(pages, None, reviews)
