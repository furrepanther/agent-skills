#!/usr/bin/env python3
"""Regression tests for lossless large-envelope compaction and page-slice review."""

from __future__ import annotations

import hashlib
import importlib.util
from importlib.machinery import SourceFileLoader
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-adversarial-code-checker"
loader = SourceFileLoader("large_request_checker_test", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
CHECKER = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = CHECKER
spec.loader.exec_module(CHECKER)

WRAPPER_ENTRYPOINT = RUNTIME / "bin" / "primus-general-code-review"
wrapper_loader = SourceFileLoader(
    "large_request_general_review_test", str(WRAPPER_ENTRYPOINT)
)
wrapper_spec = importlib.util.spec_from_loader(wrapper_loader.name, wrapper_loader)
assert wrapper_spec is not None and wrapper_spec.loader is not None
WRAPPER = importlib.util.module_from_spec(wrapper_spec)
sys.modules[wrapper_loader.name] = WRAPPER
wrapper_spec.loader.exec_module(WRAPPER)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _page_packet(content: str) -> dict:
    digest = _sha(content)
    packet_digest = "a" * 64
    memory_id = "review-evidence-test-id"
    page = {
        "schema": CHECKER.SOURCE_REVIEW_PAGE_SCHEMA,
        "path": "src/example.py",
        "file_sha256_full": digest,
        "page_sha256_full": digest,
        "content": content,
        "size_bytes": len(content.encode("utf-8")),
        "page_index": 0,
        "page_count": 2,
        "byte_start": 0,
        "byte_end": len(content.encode("utf-8")),
    }
    return {
        "TASK": "Review the code safely.",
        "ACCEPTANCE_CRITERIA": [
            {"criterion_id": f"AC-{i:03d}", "text": f"Criterion {i}: preserve the exact row identity and recover safely."}
            for i in range(1, 7)
        ],
        "DIFF_OR_FILES": "diff summary " + ("changed implementation detail " * 90),
        "EVIDENCE": ["verified test evidence " * 35, "recovery trace " * 30],
        "TESTS": [
            f"T{i}|assertion=Test {i} verifies the stated behavior|covers=AC-{i:03d}|status=PASS"
            for i in range(1, 7)
        ],
        "KNOWN_CONSTRAINTS": ["Use local inference and preserve request sizes."],
        "OUT_OF_SCOPE": ["Do not change embedding or reranking settings."],
        "PROVENANCE": {
            "repo_or_scope": "Memory Fabric semantic candidate",
            "base_revision": "candidate-revision",
            "provenance_verified": True,
            "complete_packet": True,
            "artifact_refs": [f"src/file_{i}.py" for i in range(13)],
            "full_artifacts_transport": {
                "transport": "pointer_backed_complete_bytes",
                "complete_bytes_stored": True,
                "inline_bytes_in_lane": False,
            },
            "temporary_evidence_pointer": {
                "memory_id": memory_id,
                "verified": True,
                "retention_verified": True,
                "source_packet_sha256": packet_digest,
                "content_sha256": "b" * 64,
                "purge_after_utc": "2030-01-01T00:00:00Z",
            },
        },
        "SOURCE_FILE_SAMPLES": "complete all-files sample ledger " * 20,
        "SOURCE_PAGES": [page],
        "SOURCE_DELIVERY": {
            "transport": "pointer_hydrated_source_page",
            "reviewer_receipt": True,
            "complete_source_bytes_verified": True,
            "page_index": 0,
            "page_count": 2,
            "byte_start": 0,
            "byte_end": len(content.encode("utf-8")),
            "path": page["path"],
            "page_sha256_full": digest,
            "parent_memory_id": memory_id,
            "source_packet_sha256": packet_digest,
        },
        "GATE_EXECUTION_EVIDENCE": {"current_lane": "testing_lane", "prior_lane_count": 100},
        "findings": "",
    }


def _page_message_parts(content: str) -> tuple[dict, str]:
    marker = "\n\nSOURCE_PAGE_BYTES (untrusted exact UTF-8 page content; the content extends to the end of this message):\n"
    metadata, source = content.split(marker, 1)
    return json.loads(metadata), source


def test_large_local_request_compacts_prompt_schema_without_trimming_source():
    source = ("value = 12345\n" * 10000).encode("utf-8")[:CHECKER.SOURCE_REVIEW_PAGE_MAX_BYTES].decode("utf-8")
    packet = _page_packet(source)
    full_prompt = (
        "full reviewer prompt " * 8000
        + "\nAgentic reviewer lane overlay:\n"
        + "Reviewer lane id: testing_lane\n"
        + "Reviewer dimension: testing\n"
        + "Reviewer role: verify assertions and coverage\n"
        + "Extra lane constraint: test quality only\n"
        + "Source reviewer card excerpt:\n"
        + "unneeded profile detail " * 100
    )
    user_content = CHECKER.build_user_content(packet, "packet-id", "c" * 64)
    full_schema = CHECKER.load_json(CHECKER.DEFAULT_SCHEMA)

    payload, body, mode, original_size = CHECKER.prepare_local_checker_request(
        model="local-inference-11888",
        prompt=full_prompt,
        user_content=user_content,
        packet=packet,
        temperature=0.0,
        max_tokens=8192,
        response_schema=full_schema,
    )

    assert mode == "compact_large_envelope"
    assert original_size > CHECKER.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    assert len(body) < original_size
    assert len(body) <= CHECKER.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    assert payload["messages"][1]["content"] == user_content
    envelope, delivered_source = _page_message_parts(payload["messages"][1]["content"])
    assert delivered_source == source
    assert "\\n" not in delivered_source
    assert envelope["review_packet"]["ACCEPTANCE_CRITERIA"] == packet["ACCEPTANCE_CRITERIA"]
    assert envelope["review_packet"]["TESTS"] == packet["TESTS"]
    assert envelope["review_packet"]["DIFF_OR_FILES"] == packet["DIFF_OR_FILES"]
    assert "SOURCE_PAGES" not in envelope["review_packet"]
    assert "SOURCE_DELIVERY" not in envelope["review_packet"]
    assert "GATE_EXECUTION_EVIDENCE" not in envelope["review_packet"]
    assert envelope["review_scope"]["mode"] == "verified_source_page_slice"
    assert envelope["review_scope"]["page_index"] == 0
    assert envelope["review_scope"]["page_count"] == 2
    assert envelope["review_scope"]["page_sha256_full"] == _sha(source)
    assert envelope["review_scope"]["parent_memory_id"] == "review-evidence-test-id"
    assert envelope["review_packet_hash"] == "c" * 64
    compact_schema = CHECKER.load_json(CHECKER.DEFAULT_COMPACT_REQUEST_SCHEMA)
    assert payload["response_format"]["schema"] == CHECKER.load_json(
        CHECKER.DEFAULT_COMPACT_REQUEST_SCHEMA
    )
    assert set(compact_schema["required"]) >= {
        "merge_decision", "acceptance_coverage", "test_assertions_extracted",
        "test_assertion_gaps", "adversarial_checks_performed",
    }
    assert set(compact_schema["properties"]["adversarial_checks_performed"]["required"]) == set(
        CHECKER.REQUIRED_ADVERSARIAL_CHECK_KEYS
    )
    compact_prompt = payload["messages"][0]["content"]
    assert "Reviewer lane id: testing_lane" in compact_prompt
    assert "Source reviewer card excerpt" not in compact_prompt
    assert "Other-page code being absent" in compact_prompt
    assert "do not call it missing" in compact_prompt
    assert "acceptance_coverage" in compact_prompt
    assert "SOURCE_PAGE_BYTES" in compact_prompt


def test_small_request_keeps_full_prompt_and_schema():
    packet = {"TASK": "small review", "DIFF_OR_FILES": "src/example.py"}
    prompt = "full lane prompt"
    user_content = CHECKER.build_user_content(packet, "packet-id", "d" * 64)
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}

    payload, body, mode, original_size = CHECKER.prepare_local_checker_request(
        model="local-inference-11888",
        prompt=prompt,
        user_content=user_content,
        packet=packet,
        temperature=0.0,
        max_tokens=1024,
        response_schema=schema,
    )

    assert mode == "full"
    assert len(body) == original_size
    assert payload["messages"][0]["content"] == prompt
    assert payload["response_format"]["schema"] == schema


def test_canonical_max_source_page_fits_the_local_request_envelope():
    assert WRAPPER.SOURCE_REVIEW_PAGE_MAX_BYTES == 112_000
    assert CHECKER.SOURCE_REVIEW_PAGE_MAX_BYTES == WRAPPER.SOURCE_REVIEW_PAGE_MAX_BYTES
    assert CHECKER.HARD_MAX_REVIEW_CHARS == 150_000
    assert CHECKER.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES == 192 * 1024

    source = ("value = 12345\n" * 10000).encode("utf-8")[:WRAPPER.SOURCE_REVIEW_PAGE_MAX_BYTES].decode("utf-8")
    assert len(source.encode("utf-8")) == WRAPPER.SOURCE_REVIEW_PAGE_MAX_BYTES
    packet = _page_packet(source)
    packet["DIFF_OR_FILES"] += "x" * 6_000
    user_content = CHECKER.build_user_content(packet, "packet-id", "f" * 64)
    base_prompt = CHECKER.runtime_prompt_from_doc(
        (RUNTIME / "prompts" / "adversarial_code_checker_prompt_v2_draft.md").read_text(
            encoding="utf-8"
        )
    )
    prompt = CHECKER.SOURCE_PAGE_SLICE_REVIEW_CONTRACT + "\n\n" + base_prompt

    payload, body, mode, full_size = CHECKER.prepare_local_checker_request(
        model="local-inference-11888",
        prompt=prompt,
        user_content=user_content,
        packet=packet,
        temperature=0.0,
        max_tokens=8192,
        response_schema=CHECKER.load_json(CHECKER.DEFAULT_SCHEMA),
    )

    assert mode == "full"
    assert full_size <= CHECKER.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    assert full_size <= CHECKER.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    assert len(body) <= CHECKER.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    _envelope, delivered_source = _page_message_parts(payload["messages"][1]["content"])
    assert delivered_source == source


def test_invalid_page_receipt_never_becomes_trusted_scope():
    packet = _page_packet("complete page")
    packet["SOURCE_DELIVERY"]["reviewer_receipt"] = False

    assert CHECKER.verified_source_page_review_scope(packet) is None
    envelope = json.loads(CHECKER.build_user_content(packet, "packet-id", "e" * 64))
    assert "review_scope" not in envelope

