"""Regression tests for verified source-page scope adjudication."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = SKILL_ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME_ROOT / "lib"))
ENTRYPOINT = RUNTIME_ROOT / "bin" / "primus-general-code-review"
LOADER = importlib.machinery.SourceFileLoader(
    "primus_general_code_review_page_scope_test", str(ENTRYPOINT)
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = MODULE
SPEC.loader.exec_module(MODULE)


def _verified_page_packet() -> dict:
    path = "repo/example.py"
    content = "def f():\n    return 1\n" * 50
    artifact = {
        "path": path,
        "content": content,
        "file_sha256_full": MODULE._source_content_sha256(content, path),
    }
    pages = MODULE._source_review_pages_from_artifacts([artifact], page_bytes=256)
    samples, samples_sha256 = MODULE._source_file_samples_from_artifacts([artifact])
    parent_digest = "a" * 64
    pointer = {
        "memory_id": "verified-page-parent",
        "verified": True,
        "retention_verified": True,
        "content_sha256": "b" * 64,
        "source_packet_sha256": parent_digest,
    }
    packet = {
        "DIFF_OR_FILES": [{"path": path, "diff": "return 1"}],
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
    page_packet = MODULE._attach_source_review_page(
        packet,
        pointer=pointer,
        source_page=pages[1],
        source_samples=samples,
        source_samples_sha256=samples_sha256,
        lane_id="page-scope-test",
    )
    return page_packet


def _false_absence_finding() -> dict:
    return {
        "id": "page-transport",
        "blocking": True,
        "location": "SOURCE_PAGES",
        "observed_evidence": (
            "Only 2 of 12 chunks delivered; chunks 2-11 omitted, so implementation "
            "and tests are not visible."
        ),
        "failure_scenario": "The reviewer saw one intentional page only.",
        "required_fix": "Provide the remaining chunks for review.",
    }


def test_verified_pointer_without_page_bytes_never_clears_missing_source():
    packet = _verified_page_packet()
    for key in ("SOURCE_PAGES", "SOURCE_DELIVERY", "SOURCE_FILE_SAMPLES"):
        packet.pop(key, None)
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "source is absent"},
        "findings": [_false_absence_finding()],
    }
    assert MODULE.verified_source_page_review_scope(packet) is None
    assert MODULE.pointer_only_evidence_block(result, packet) is False
    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is False
    assert result["findings"][0]["blocking"] is True
    assert result["merge_decision"]["decision"] == "insufficient_evidence"


def test_verified_sibling_page_complaint_is_nonblocking_without_repair_call():
    packet = _verified_page_packet()
    result = {
        "merge_decision": {"decision": "block", "reason": "missing chunks"},
        "findings": [_false_absence_finding()],
    }

    assert MODULE.verified_source_page_review_scope(packet) is not None
    assert MODULE.verified_source_page_scope_only_block(result, packet) is True
    assert MODULE.targeted_repair_reason(result, "", packet, 0) == ""
    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
    assert result["findings"][0]["blocking"] is False
    assert result["findings"][0]["disposition"] == "verified_source_page_scope"
    assert result["merge_decision"]["decision"] == "no_blocking_defect_found"


def test_canonical_source_packet_digest_clears_actual_chunk_omission_wording():
    packet = _verified_page_packet()
    result = {
        "merge_decision": {"decision": "block", "reason": "unseen source chunks"},
        "findings": [{
            "id": "source-page-visibility",
            "blocking": True,
            "severity": "High",
            "location": "review_packet overall",
            "observed_evidence": (
                "Only chunks 1 (entry index) and 12 (partial source diff) are visible; "
                "10 of 12 chunks omitted."
            ),
            "failure_scenario": "The source and tests cannot be checked in this page call.",
            "required_fix": "Provide chunks 2-11 containing implementation and test source.",
        }],
    }

    assert "packet_sha256" not in packet["PROVENANCE"]["temporary_evidence_pointer"]
    assert MODULE.verified_source_page_review_scope(packet) is not None
    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
    assert result["findings"][0]["blocking"] is False
    assert result["findings"][0]["disposition"] == "verified_source_page_scope"
    assert result["merge_decision"]["decision"] == "no_blocking_defect_found"


def test_review_packet_chunk_content_and_delivery_wording_is_recognized():
    packet = _verified_page_packet()
    result = {
        "merge_decision": {"decision": "block", "reason": "incomplete review packet"},
        "findings": [{
            "id": "source-page-visibility",
            "blocking": True,
            "severity": "High",
            "location": "review_packet overall",
            "observed_evidence": (
                "Chunks 2-11 contain TESTS, KNOWN_CONSTRAINTS, and source code, "
                "but are not delivered to this reviewer."
            ),
            "required_fix": "Provide chunks 2-11 so the complete source can be reviewed.",
        }],
    }

    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
    assert result["findings"][0]["blocking"] is False
    assert result["findings"][0]["disposition"] == "verified_source_page_scope"


def test_middle_page_request_is_recognized_but_runtime_chunk_bug_is_not():
    packet = _verified_page_packet()
    page_finding = {
        "id": "source-page-visibility",
        "blocking": True,
        "location": "review packet transport",
        "observed_evidence": "Cannot verify the full source without the middle chunks.",
        "required_fix": "Provide the middle chunks to complete this page review.",
    }
    runtime_finding = {
        "id": "runtime-data-loss",
        "blocking": True,
        "location": "tools/worker.py:88",
        "observed_evidence": "The worker drops chunks 2-11 before delivery.",
        "required_fix": "Provide chunks 2-11 to the persistence queue.",
    }

    assert MODULE._is_verified_page_absence_finding(page_finding, packet) is True
    assert MODULE._is_verified_page_absence_finding(runtime_finding, packet) is False


def test_model_invented_managed_manifest_omission_is_transport_only_with_valid_receipt():
    packet = _verified_page_packet()
    observed = (
        "10 of 12 chunks (indices 2-11) omitted; only chunk 1 (file index, AC list) "
        "and chunk 12 (partial source tail) are present."
    )
    required = "Provide chunks 2-11 so all changed files and test assertions are reviewed."
    for location in (
        "managed_prompt_manifest / visible chunks",
        "packet transport: chunks 2-11 omitted",
    ):
        result = {
            "merge_decision": {"decision": "insufficient_evidence", "reason": "source missing"},
            "findings": [{
                "id": "model-invented-page-omission",
                "blocking": True,
                "severity": "High",
                "location": location,
                "observed_evidence": observed,
                "required_fix": required,
            }],
        }
        assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
        assert result["findings"][0]["blocking"] is False
        assert result["findings"][0]["disposition"] == "verified_source_page_scope"

    invalid_packet = _verified_page_packet()
    invalid_packet["SOURCE_DELIVERY"]["reviewer_receipt"] = False
    finding = {
        "location": "managed_prompt_manifest / visible chunks",
        "observed_evidence": observed,
        "required_fix": required,
    }
    assert MODULE._is_verified_page_absence_finding(finding, invalid_packet) is False


def test_page_scope_adjudication_keeps_independent_code_finding_blocking():
    packet = _verified_page_packet()
    actual_bug = {
        "id": "real-bug",
        "blocking": True,
        "location": "cache identity check",
        "observed_evidence": "stale vector content can be reused after mutation",
        "required_fix": "bind cache identity to the current mutation epoch",
    }
    result = {
        "merge_decision": {"decision": "block", "reason": "page omission and code bug"},
        "findings": [_false_absence_finding(), actual_bug],
    }

    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
    assert result["findings"][0]["blocking"] is False
    assert result["findings"][1]["blocking"] is True
    assert result["merge_decision"]["decision"] == "block"


def test_code_finding_with_transport_words_is_not_cleared_by_page_receipt():
    result = {
        "merge_decision": {"decision": "block", "reason": "application data loss"},
        "findings": [{
            "id": "application-data-loss",
            "blocking": True,
            "location": "packet.py",
            "observed_evidence": "source bytes are missing from the encoded message",
            "required_fix": "preserve source bytes in the application message",
        }],
    }
    assert MODULE.resolve_verified_pointer_transport_block(result, _verified_page_packet()) is False
    assert result["findings"][0]["blocking"] is True
    assert result["merge_decision"]["decision"] == "block"


def test_review_packet_filename_is_not_a_page_visibility_location():
    result = {
        "merge_decision": {"decision": "block", "reason": "application drops pages"},
        "findings": [{
            "id": "application-page-loss",
            "blocking": True,
            "location": "review_packet.py",
            "observed_evidence": "pages 2-11 are missing from the application output",
            "required_fix": "provide the missing pages in the application output",
        }],
    }
    assert MODULE.resolve_verified_pointer_transport_block(result, _verified_page_packet()) is False
    assert result["findings"][0]["blocking"] is True
    assert result["merge_decision"]["decision"] == "block"


def test_page_range_location_is_recognized_only_at_review_scope():
    finding = {
        "location": "pages 2-11 (missing from output)",
        "observed_evidence": "pages 2-11 are missing from the review output",
        "required_fix": "provide the missing pages for review",
    }
    packet = _verified_page_packet()
    assert MODULE._is_verified_page_absence_finding(finding, packet) is True
    finding["location"] = "review_packet.py: pages 2-11 (missing from output)"
    assert MODULE._is_verified_page_absence_finding(finding, packet) is False


def test_page_scope_adjudication_keeps_independent_nonblocking_finding_unresolved():
    packet = _verified_page_packet()
    finding = {
        "id": "independent-observation",
        "blocking": False,
        "location": "cache identity check",
        "observed_evidence": "an independent test gap remains",
        "required_fix": "verify the cache identity boundary",
    }
    result = {
        "merge_decision": {"decision": "block", "reason": "page omission and code observation"},
        "findings": [_false_absence_finding(), finding],
    }

    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
    assert result["findings"][0]["disposition"] == "verified_source_page_scope"
    assert result["findings"][1] == finding
    assert result["merge_decision"]["decision"] == "insufficient_evidence"
    assert "page omission and code observation" in result["merge_decision"]["reason"]


def test_page_scope_adjudication_preserves_independent_gaps_and_risks():
    for field, value in (
        ("test_assertion_gaps", [{"requirement_id": "R1", "gap": "Recovery is untested."}]),
        ("residual_risks", ["A worker may remain orphaned."]),
    ):
        result = {
            "merge_decision": {"decision": "block", "reason": "page omission"},
            "findings": [_false_absence_finding()],
            field: value,
        }

        assert MODULE.resolve_verified_pointer_transport_block(result, _verified_page_packet()) is True
        assert result[field] == value
        assert result["merge_decision"]["decision"] == "insufficient_evidence"


def test_invalid_page_receipt_does_not_clear_page_absence_claim():
    packet = _verified_page_packet()
    packet["SOURCE_DELIVERY"]["reviewer_receipt"] = False
    result = {
        "merge_decision": {"decision": "block", "reason": "missing chunks"},
        "findings": [_false_absence_finding()],
    }

    assert MODULE.verified_source_page_review_scope(packet) is None
    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is False
    assert result["findings"][0]["blocking"] is True
    assert result["merge_decision"]["decision"] == "block"


def test_insufficient_evidence_with_an_independent_finding_stays_blocked():
    packet = _verified_page_packet()
    result = {
        "merge_decision": {"decision": "insufficient_evidence", "reason": "two gaps"},
        "findings": [
            _false_absence_finding(),
            {
                "id": "unproven-behavior",
                "blocking": True,
                "location": "recovery behavior",
                "observed_evidence": "recovery behavior was not demonstrated",
                "required_fix": "provide a deterministic recovery test",
            },
        ],
    }

    assert MODULE.resolve_verified_pointer_transport_block(result, packet) is True
    assert result["findings"][0]["blocking"] is False
    assert result["findings"][1]["blocking"] is True
    assert result["merge_decision"]["decision"] == "insufficient_evidence"


def test_recovered_local_retry_evidence_survives_lane_receipt_compaction():
    route = {
        "router_url": "http://127.0.0.1:11888/v1",
        "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1",
        "model_alias": MODULE.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False,
        "direct_backend_used": False,
        "route_evidence_verified": True,
        "route_header_consistent": True,
        "router_input_integrity": "unchunked-v1",
        "request_id": "successful-request-id",
        "evidence_ref": "local-router-success",
        "structured_output_error_attempts": [{
            "attempt": 1,
            "http_status": 502,
            "error_type": "structured_output_failed",
            "request_hash": "a" * 64,
            "response_hash": "b" * 64,
            "request_id": "",
            "route": "worker_error",
            "adapter_id": "primus-inference-router",
            "adapter_version": "router-contract-v1",
            "cloud_used": False,
            "direct_backend_used": False,
            "route_evidence_verified": True,
            "action": "retry",
        }],
    }
    receipt = MODULE.compact_route_receipt({"route_evidence": route}, lane_id="retry-test")

    assert receipt["structured_output_error_attempts"] == route["structured_output_error_attempts"]
    assert MODULE.local_route_receipt_valid(receipt) is True
    receipt["structured_output_error_attempts"][0]["cloud_used"] = True
    assert MODULE.local_route_receipt_valid(receipt) is False
