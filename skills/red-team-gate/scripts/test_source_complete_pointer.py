#!/usr/bin/env python3
"""Regression proof for large source-complete pointer-backed review packets."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
LIB = RUNTIME / "lib"
ENTRYPOINT = RUNTIME / "bin" / "primus-general-code-review"
sys.path.insert(0, str(LIB))
loader = importlib.machinery.SourceFileLoader("primus_general_code_review_test", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = module
spec.loader.exec_module(module)


def main() -> int:
    assert module.temporary_evidence_source_metadata(
        {"PROVENANCE": {"repo_or_scope": "memory-fabric candidate"}},
        hostname="Datacube-254",
    ) == ("Datacube", "Datacube / memory-fabric candidate")
    assert module.temporary_evidence_source_metadata(
        {"PROVENANCE": {"repo_or_scope": "production"}},
        hostname="primus.local",
    ) == ("Primus", "Primus / production")
    try:
        module.temporary_evidence_source_metadata(
            {"PROVENANCE": {"repo_or_scope": "memory-fabric candidate"}},
            hostname="unknown-host",
        )
    except RuntimeError as exc:
        assert "unrecognized host" in str(exc)
    else:
        raise AssertionError("temporary evidence accepted an unrecognized host")

    # A complete empty force_exact response from the durable API index is
    # conclusive for a new packet. The slow legacy Chroma fallback must not be
    # called after that proof, or source packet setup can exceed gateway limits.
    saved_memory_api_json = module._memory_api_json
    saved_common_mcp_memory_call = module._common_mcp_memory_call
    exact_requests = []
    module._memory_api_json = lambda path, payload: (
        exact_requests.append((path, dict(payload)))
        or {"status": "ok", "count": 0, "total_available": 0, "results": []}
    )
    module._common_mcp_memory_call = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("empty authoritative exact result must not start Chroma fallback")
    )
    try:
        assert module._find_temporary_evidence_by_packet(
            title="TEMP review evidence idempotency regression",
            content_sha256="a" * 64,
            packet_sha256="b" * 64,
        ) is None
        assert len(exact_requests) == 1
        assert exact_requests[0][0] == "/search"
        assert exact_requests[0][1]["force_exact"] is True
    finally:
        module._memory_api_json = saved_memory_api_json
        module._common_mcp_memory_call = saved_common_mcp_memory_call

    # Cleanup must use the supported exact-ID Memory API. The old guessed
    # memory_delete MCP tool was not advertised by the gateway and left review
    # pointers behind after a successful gate run.
    saved_memory_api_json = module._memory_api_json
    saved_verify_pointer = module.verify_temporary_evidence_pointer
    cleanup_calls = []

    def fake_cleanup_api(path, payload):
        cleanup_calls.append((path, dict(payload)))
        if path == "/memory/delete":
            return {
                "status": "ok",
                "found": True,
                "deleted": True,
                "memory_id": payload["memory_id"],
            }
        if path == "/search":
            return {"status": "ok", "count": 0, "total_available": 0, "results": []}
        raise AssertionError(f"unexpected Memory API route: {path}")

    module._memory_api_json = fake_cleanup_api
    module.verify_temporary_evidence_pointer = lambda _pointer: None
    try:
        deleted_ids = module.purge_temporary_evidence_pointers(
            [
                {
                    "memory_id": "temporary-root-1",
                    "entry_id": "temporary-root-1",
                    "record_kind": "temporary_review_evidence",
                    "canonical": False,
                }
            ]
        )
        assert deleted_ids == ["temporary-root-1"]
        assert [path for path, _payload in cleanup_calls] == ["/memory/delete", "/search"]
        assert cleanup_calls[0][1]["memory_id"] == "temporary-root-1"
        assert cleanup_calls[1][1]["query"] == "temporary-root-1"
        assert cleanup_calls[1][1]["force_exact"] is True
    finally:
        module._memory_api_json = saved_memory_api_json
        module.verify_temporary_evidence_pointer = saved_verify_pointer

    # A chunked cleanup must resume after interruption midway through child
    # deletion. Every surviving child is revalidated and every missing child
    # is proved absent by exact ID before the second pass mutates anything.
    saved_memory_api_json = module._memory_api_json
    saved_memory_exact_result = module._memory_exact_result
    saved_delete = module._delete_temporary_evidence_exact_and_verify
    purge_after = "2026-12-09T00:00:00Z"
    packet_sha = "d" * 64
    full_content = "chunk-zero-content" + "chunk-one-content"
    content_sha = module._text_sha256(full_content)
    records = {}
    child_refs = []
    for index, child_content in enumerate(("chunk-zero-content", "chunk-one-content")):
        child_id = f"temporary-resume-child-{index}"
        child_sha = module._text_sha256(child_content)
        child_metadata = {
            "purge_after_utc": purge_after,
            "parent_content_sha256": content_sha,
            "parent_packet_sha256": packet_sha,
            "chunk_index": index,
            "chunk_count": 2,
            "chunk_content_sha256": child_sha,
        }
        envelope = module._chunk_envelope_content(
            chunk_content=child_content,
            chunk_metadata=child_metadata,
        )
        envelope_sha = module._text_sha256(envelope)
        records[child_id] = {
            "memory_id": child_id,
            "entry_id": child_id,
            "content": envelope,
            "metadata": {
                "temporary": True,
                "canonical": False,
                "retention_verified": True,
                "record_kind": "temporary_review_evidence_chunk",
                "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
                "parent_content_sha256": content_sha,
                "parent_packet_sha256": packet_sha,
                "chunk_index": index,
                "chunk_count": 2,
                "chunk_content_sha256": child_sha,
                "purge_after_utc": purge_after,
            },
        }
        child_refs.append({
            "memory_id": child_id,
            "entry_id": child_id,
            "chunk_index": index,
            "chunk_content_sha256": child_sha,
            "envelope_sha256": envelope_sha,
            "char_count": len(child_content),
            "utf8_bytes": len(child_content.encode("utf-8")),
        })

    root_id = "temporary-resume-root"
    manifest_content = module._chunk_manifest_content(
        content_sha256=content_sha,
        packet_sha256=packet_sha,
        purge_after_utc=purge_after,
        chunks=child_refs,
    )
    manifest_sha = module._text_sha256(manifest_content)
    root_metadata = {
        "temporary": True,
        "canonical": False,
        "record_kind": "temporary_review_evidence",
        "retention_verified": True,
        "purge_after_utc": purge_after,
        "content_sha256": content_sha,
        "packet_sha256": packet_sha,
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
        "chunk_count": 2,
        "manifest_content_sha256": manifest_sha,
    }
    records[root_id] = {
        "memory_id": root_id,
        "entry_id": root_id,
        "content": manifest_content,
        "metadata": root_metadata,
    }
    resume_pointer = {
        "memory_id": root_id,
        "entry_id": root_id,
        "record_kind": "temporary_review_evidence",
        "verified": True,
        "canonical": False,
        "retention_verified": True,
        "source_packet_sha256": packet_sha,
        "content_sha256": content_sha,
        "purge_after_utc": purge_after,
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
        "chunk_count": 2,
        "manifest_content_sha256": manifest_sha,
    }

    def resume_api(path, payload):
        if path == "/search":
            memory_id = payload["query"]
            item = records.get(memory_id)
            return {"status": "ok", "results": [dict(item)] if item else []}
        if path == "/memory/delete":
            item = records.pop(payload["memory_id"], None)
            return {
                "status": "ok",
                "found": item is not None,
                "deleted": item is not None,
                "memory_id": payload["memory_id"],
            }
        raise AssertionError(f"unexpected resume-cleanup route: {path}")

    module._memory_api_json = resume_api
    module._memory_exact_result = lambda memory_id, **_kwargs: dict(records[memory_id])
    delete_calls = []
    interrupted = False

    def interrupt_once(memory_id, entry_id, **kwargs):
        nonlocal interrupted
        saved_delete(memory_id, entry_id, **kwargs)
        delete_calls.append(memory_id)
        if memory_id == child_refs[0]["memory_id"] and not interrupted:
            interrupted = True
            raise RuntimeError("simulated interruption after first child delete")

    module._delete_temporary_evidence_exact_and_verify = interrupt_once
    try:
        try:
            module.purge_temporary_evidence_pointers([resume_pointer])
        except RuntimeError as exc:
            assert "simulated interruption" in str(exc)
        else:
            raise AssertionError("first cleanup pass did not simulate interruption")
        assert child_refs[0]["memory_id"] not in records
        assert root_id in records

        # A bad surviving child must still fail closed before the retry deletes
        # any remaining records.
        child_one = records[child_refs[1]["memory_id"]]
        child_one["metadata"]["canonical"] = True
        try:
            module.purge_temporary_evidence_pointers([resume_pointer])
        except RuntimeError as exc:
            assert "canonical verification" in str(exc)
        else:
            raise AssertionError("resumed cleanup accepted a canonical child")
        assert child_refs[1]["memory_id"] in records
        assert root_id in records
        child_one["metadata"]["canonical"] = False

        module._delete_temporary_evidence_exact_and_verify = saved_delete
        resumed_deleted = module.purge_temporary_evidence_pointers([resume_pointer])
        assert resumed_deleted == [child_refs[1]["memory_id"], root_id]
        assert records == {}
    finally:
        module._memory_api_json = saved_memory_api_json
        module._memory_exact_result = saved_memory_exact_result
        module._delete_temporary_evidence_exact_and_verify = saved_delete

    saved_memory_api_json = module._memory_api_json
    saved_memory_exact_result = module._memory_exact_result
    saved_memory_record_content = module._memory_record_content
    saved_require_temporary_record_proof = module._require_temporary_record_proof
    saved_verify_optional_temporary_metadata = module._verify_optional_temporary_metadata
    partial_envelope = {
        "temporary": True,
        "canonical": False,
        "retention_verified": True,
        "record_kind": "temporary_review_evidence_chunk",
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
    }
    partial_content = json.dumps(partial_envelope, sort_keys=True)
    partial_digest = module._text_sha256(partial_content)
    partial_calls = []

    def fake_partial_api(path, payload):
        partial_calls.append((path, dict(payload)))
        if path == "/memory/delete":
            return {"status": "ok", "found": True, "deleted": True, "memory_id": payload["memory_id"]}
        if path == "/search":
            return {"status": "ok", "count": 0, "total_available": 0, "results": []}
        raise AssertionError(f"unexpected Memory API route: {path}")

    module._memory_api_json = fake_partial_api
    module._memory_exact_result = lambda *_args, **_kwargs: {"metadata": {}, "content": partial_content}
    module._memory_record_content = lambda *_args, **_kwargs: partial_content
    module._require_temporary_record_proof = lambda *_args, **_kwargs: None
    module._verify_optional_temporary_metadata = lambda *_args, **_kwargs: None
    try:
        partial_deleted = module.purge_partial_temporary_evidence(
            [
                {
                    "memory_id": "temporary-child-1",
                    "entry_id": "temporary-child-1",
                    "envelope_sha256": partial_digest,
                }
            ]
        )
        assert partial_deleted == ["temporary-child-1"]
        assert [path for path, _payload in partial_calls] == ["/memory/delete", "/search"]
    finally:
        module._memory_api_json = saved_memory_api_json
        module._memory_exact_result = saved_memory_exact_result
        module._memory_record_content = saved_memory_record_content
        module._require_temporary_record_proof = saved_require_temporary_record_proof
        module._verify_optional_temporary_metadata = saved_verify_optional_temporary_metadata

    saved_memory_api_json = module._memory_api_json
    module._memory_api_json = lambda _path, payload: {
        "status": "ok",
        "found": True,
        "deleted": False,
        "memory_id": payload.get("memory_id"),
    }
    module.verify_temporary_evidence_pointer = lambda _pointer: None
    try:
        try:
            module.purge_temporary_evidence_pointers(
                [
                    {
                        "memory_id": "temporary-root-2",
                        "entry_id": "temporary-root-2",
                        "record_kind": "temporary_review_evidence",
                        "canonical": False,
                    }
                ]
            )
        except RuntimeError as exc:
            assert "did not confirm deletion" in str(exc)
        else:
            raise AssertionError("cleanup accepted a non-deletion API receipt")
    finally:
        module._memory_api_json = saved_memory_api_json
        module.verify_temporary_evidence_pointer = saved_verify_pointer

    client_type = module._load_common_mcp_client()
    client_origin = Path(sys.modules[client_type.__module__].__file__).resolve()
    assert client_origin.name == "common_mcp_client.py"

    captured = {}
    module._common_mcp_memory_call = lambda tool, payload: (
        captured.update({"tool": tool, "payload": payload})
        or {"status": "complete", "memory_id": "entry-1", "entry_id": "entry-1"}
    )
    module._write_temporary_evidence_via_async_mcp(
        content="evidence",
        metadata={},
        idempotency_key="idempotency-1",
    )
    assert captured["tool"] == "memory_store"
    assert "idempotency_key" not in captured["payload"]
    assert captured["payload"]["metadata"]["idempotency_key"] == "idempotency-1"

    saved = {
        name: os.environ.get(name)
        for name in ("PRIMUS_MEMORY_API_URL", "ANTIGRAVITY_MEMORY_API_URL", "MEMORY_API_URL")
    }
    try:
        for name in saved:
            os.environ.pop(name, None)
        assert module.resolve_memory_api_url() == "http://127.0.0.1:8001"
        os.environ["PRIMUS_MEMORY_API_URL"] = "http://127.0.0.1:9123/"
        assert module.resolve_memory_api_url() == "http://127.0.0.1:9123"
        os.environ["PRIMUS_MEMORY_API_URL"] = "https://example.invalid:9123"
        try:
            module.resolve_memory_api_url()
        except ValueError:
            pass
        else:
            raise AssertionError("remote Memory Fabric endpoint was accepted")
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    chunks = module._split_temporary_evidence_content(
        "y" * (module.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_CHARS * 17)
    )
    assert len(chunks) == 17
    assert len(chunks) <= module.MAX_TEMP_EVIDENCE_CHUNKS

    # The current full review packet is 3,272,550 serialized characters. It
    # must fit the bounded manifest without dropping or truncating source.
    large_packet = ('"\\\n' * 1_090_850)
    assert len(large_packet) == 3_272_550
    large_chunks = module._split_temporary_evidence_content(large_packet)
    assert len(large_chunks) == 63
    assert "".join(large_chunks) == large_packet
    for chunk in large_chunks:
        assert len(chunk) <= module.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_CHARS
        assert len(chunk.encode("utf-8")) <= module.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_UTF8_BYTES
    envelope = module._chunk_envelope_content(
        chunk_content=large_chunks[0],
        chunk_metadata={
            "purge_after_utc": "2026-12-09T00:00:00Z",
            "parent_content_sha256": "a" * 64,
            "parent_packet_sha256": "b" * 64,
            "chunk_index": 0,
            "chunk_count": len(large_chunks),
            "chunk_content_sha256": "c" * 64,
        },
    )
    module._assert_temporary_evidence_store_content_fits(envelope)

    at_manifest_cap = module._split_temporary_evidence_content(
        "z" * (module.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_CHARS * module.MAX_TEMP_EVIDENCE_CHUNKS)
    )
    assert len(at_manifest_cap) == module.MAX_TEMP_EVIDENCE_CHUNKS
    try:
        module._split_temporary_evidence_content(
            "z" * (module.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_CHARS * (module.MAX_TEMP_EVIDENCE_CHUNKS + 1))
        )
    except ValueError as exc:
        assert f"{module.MAX_TEMP_EVIDENCE_CHUNKS + 1} chunks > {module.MAX_TEMP_EVIDENCE_CHUNKS}" in str(exc)
    else:
        raise AssertionError("temporary evidence accepted a packet beyond its bounded manifest")

    content = "source-bytes\n" + ("x" * 20_000)
    digest = module._source_content_sha256(content, "repo/example.py")
    artifact = {
        "path": "repo/example.py",
        "content": content,
        "file_sha256_full": digest,
        "size_bytes": len(content.encode("utf-8")),
    }
    packet = {
        "TASK": "large source packet",
        "ACCEPTANCE_CRITERIA": ["pointer transport is reachable"],
        "DIFF_OR_FILES": ["repo/example.py"],
        "TESTS": ["pointer regression"],
        "EVIDENCE": [{
            "id": "EV-1",
            "criterion_id": "AC-001",
            "status": "pass",
            "test_or_locus": "source-complete pointer test",
            "input_boundary": "one full artifact over the inline lane ceiling",
            "observed_outcome": "all source bytes are pointer hydrated and digest checked",
            "artifact_ref": "inline:test_source_complete_pointer.py",
        }],
        "KNOWN_CONSTRAINTS": ["local-only"],
        "OUT_OF_SCOPE": ["deployment"],
        "PROVENANCE": {
            "require_temporary_evidence_pointer": True,
            "artifact_refs": [artifact["path"]],
        },
        "FULL_ARTIFACTS": [artifact],
        "SOURCE_ARTIFACTS": [artifact],
    }
    source_artifacts, source_delivery = module._source_artifacts_from_full_artifacts(packet)
    assert source_artifacts is not None and source_delivery is not None
    packet["PROVENANCE"]["source_delivery"] = source_delivery
    pointer = {
        "memory_id": "temporary-review-regression",
        "record_kind": "temporary_review_evidence",
        "verified": True,
        "retention_verified": True,
        "content_sha256": "a" * 64,
        "packet_sha256": "b" * 64,
    }
    module.write_temporary_evidence_record = lambda _packet: dict(pointer)
    module.verify_temporary_evidence_pointer = lambda _pointer: None

    result = module.ensure_temporary_evidence_pointer(packet, 12_000)
    provenance = result["PROVENANCE"]
    assert "SOURCE_ARTIFACTS" not in result
    assert provenance["full_artifacts_transport"]["transport"] == "pointer_backed_complete_bytes"
    assert provenance["temporary_evidence_pointer"]["memory_id"] == pointer["memory_id"]

    # Exercise the continuation validator with an intentionally small test
    # page; production defaults are larger to reduce local inference calls.
    pages = module._source_review_pages_from_artifacts(
        result["FULL_ARTIFACTS"], page_bytes=400
    )
    assert len(pages) > 1
    samples, samples_sha256 = module._source_file_samples_from_artifacts(result["FULL_ARTIFACTS"])
    page_packet = module._attach_source_review_page(
        result,
        pointer=provenance["temporary_evidence_pointer"],
        source_page=pages[0],
        source_samples=samples,
        source_samples_sha256=samples_sha256,
        lane_id="source-page-regression",
    )
    module.validate_source_review_page_delivery(page_packet)
    module.validate_source_file_sample_delivery(page_packet)
    lane_packets, lane_packet_pages, lane_budget = module.lane_packets_for_source_pages(
        result,
        12_000,
        source_pages=pages,
        pointer_already_verified=True,
        source_samples=samples,
        source_samples_sha256=samples_sha256,
        lane_id="source-complete-lane-boundary",
    )
    assert lane_budget <= module.MAX_SAFE_LANE_REVIEW_CHARS
    assert len(lane_packets) == len(pages) == len(lane_packet_pages)
    assert [packet["SOURCE_PAGES"][0]["page_index"] for packet in lane_packets] == list(
        range(len(pages))
    )
    assert [page["page_index"] for page in lane_packet_pages if page] == list(
        range(len(pages))
    )
    assert page_packet["SOURCE_FILE_SAMPLES"].startswith("0\t")
    assert page_packet["SOURCE_DELIVERY"]["file_sample_bytes_per_file"] == 32
    assert page_packet["SOURCE_DELIVERY"]["file_sample_total_bytes"] == len(
        samples[0]["sample"].encode("utf-8")
    )
    assert page_packet["SOURCE_DELIVERY"]["file_sha256_full_order"] == "SOURCE_FILE_SAMPLES.path_order"
    assert len(page_packet["SOURCE_DELIVERY"]["file_sha256_full"][0]) == 64
    tampered = module.deep_copy_json(page_packet)
    tampered["SOURCE_FILE_SAMPLES"] = '{"path":"repo/wrong.py","sample":"source-by"}'
    try:
        module.validate_source_file_sample_delivery(tampered)
    except ValueError:
        pass
    else:
        raise AssertionError("source sample path tampering was accepted")
    normalized, _, _ = module.checker_normalized_packet(page_packet)
    assert normalized["SOURCE_PAGES"][0]["content"] == pages[0]["content"]
    assert normalized["SOURCE_DELIVERY"]["reviewer_receipt"] is True
    assert module.checker_user_content_chars(page_packet) < 12_000

    indexed = module.compact_complete_evidence_packet(
        [
            {"path": "mcp-agent-mail/src/a.py", "diff": "return durable_failure"},
            {"path": "SimpleMem/MCP/server/http_server.py", "diff": "raise explicit_conflict"},
        ],
        2_000,
    )
    assert "prefix_table=m:mcp-agent-mail/|a:agent-mail-link/|s:SimpleMem/" in indexed
    assert "path=m:src/a.py" in indexed
    assert "path=s:MCP/server/http_server.py" in indexed
    assert "evidence=return durable_failure" in indexed

    scoped_gate = module._scope_lane_acceptance_criteria(
        {
            "ACCEPTANCE_CRITERIA": [
                {"criterion_id": "AC-001", "text": "source"},
                {"criterion_id": "AC-006", "text": "local router and Grumpy lane"},
            ],
            "EVIDENCE": [
                {"id": "EV-1", "criterion_id": "AC-001", "status": "pass"},
                {"id": "EV-6", "criterion_id": "AC-006", "status": "pass"},
            ],
            "TESTS": [
                "T-001 criterion=AC-001 assertion=source pass",
                "T-006 criterion=AC-006 assertion=router pass",
            ],
        }
    )
    assert [row["criterion_id"] for row in scoped_gate["ACCEPTANCE_CRITERIA"]] == ["AC-001"]
    assert [row["id"] for row in scoped_gate["EVIDENCE"]] == ["EV-1"]
    assert scoped_gate["TESTS"] == ["T-001 criterion=AC-001 assertion=source pass"]

    complete_tests = [
        "T-001 criterion=AC-001 assertion=builder rejects incomplete or mismatched artifact bytes; source-complete-pointer verifies exact pointer, page, sample, and digest receipts; observed=pass",
        "T-002 criterion=AC-002 assertion=identity, peer-token, routing, contact, and notification negative tests reject stale or ambiguous state without replacement identity creation; observed=pass",
    ]
    retained_tests = module.compact_tests_evidence(complete_tests, 1_600)
    assert retained_tests == complete_tests
    assert "..." not in json.dumps(retained_tests)
    compacted_tests = module.compact_tests_evidence(complete_tests * 4, 500)
    assert all(
        isinstance(row, str)
        and row.startswith("T")
        and " assertion=" in row
        and "; observed=" in row
        for row in compacted_tests
    )

    path_index = module.compact_complete_evidence_packet(
        ["mcp-agent-mail/src/a.py", "SimpleMem/MCP/server/http_server.py"],
        2_000,
    )
    rebound_path_index = module.compact_packet_section_for_key(
        "DIFF_OR_FILES", path_index, 1_200
    )
    assert rebound_path_index.startswith("complete_path_index=yes;")
    assert module._source_paths_from_diff(rebound_path_index) == [
        "mcp-agent-mail/src/a.py",
        "SimpleMem/MCP/server/http_server.py",
    ]

    scoped = module.deep_copy_json(page_packet)
    scoped["DIFF_OR_FILES"] = ["repo/example.py"]
    scoped_page = module._attach_source_review_page(
        scoped,
        pointer=provenance["temporary_evidence_pointer"],
        source_page=pages[0],
        source_samples=samples,
        source_samples_sha256=samples_sha256,
        lane_id="scoped-source-regression",
    )
    assert scoped_page["SOURCE_DELIVERY"]["file_sample_count"] == 1
    module.validate_source_file_sample_delivery(scoped_page)

    grumpy_with_page = module.build_grumpy_packet(
        page_packet,
        [],
        1_800,
        500,
        120,
    )
    assert isinstance(grumpy_with_page["DIFF_OR_FILES"], str)
    assert grumpy_with_page["SOURCE_DELIVERY"]["reviewer_receipt"] is True

    # A transport complaint may coexist with an independent substantive
    # blocker. Only the transport finding is cleared; the real blocker stays.
    mixed_result = {
        "merge_decision": {"decision": "block"},
        "findings": [
            {
                "id": "transport",
                "blocking": True,
                "location": "SOURCE_PAGES",
                "observed_evidence": "only one source page is visible",
                "required_fix": "provide verified pointer hydration for complete source bytes",
            },
            {
                "id": "real",
                "blocking": True,
                "location": "runtime behavior",
                "observed_evidence": "replay can duplicate a delivery",
                "required_fix": "add an idempotency assertion",
            },
        ],
    }
    assert not module.pointer_only_evidence_block(mixed_result, page_packet)
    assert module.resolve_verified_pointer_transport_block(mixed_result, page_packet)
    assert mixed_result["findings"][0]["blocking"] is False
    assert mixed_result["findings"][1]["blocking"] is True
    assert mixed_result["merge_decision"]["decision"] == "block"

    sample_transport_result = {
        "merge_decision": {"decision": "insufficient_evidence"},
        "findings": [
            {
                "blocking": False,
                "location": "review_packet.SOURCE_FILE_SAMPLES",
                "observed_evidence": "Samples are truncated to 32 bytes per file.",
                "required_fix": "Cross-reference the full source bytes in the temporary Memory Fabric pointer.",
            }
        ],
    }
    assert module.pointer_only_evidence_block(sample_transport_result, page_packet)
    assert module.resolve_verified_pointer_transport_block(sample_transport_result, page_packet)
    assert sample_transport_result["merge_decision"]["decision"] == "no_blocking_defect_found"

    rows = module.compact_tests_evidence(
        [
            "T-001 AC-001 complete source receipt PASS",
            "T-002 AC-002 stale identity rejected PASS",
        ],
        500,
    )
    assert isinstance(rows, list)
    assert rows[0].startswith("T-001")
    assert rows[1].startswith("T-002")

    evidence_rows = module.compact_evidence_ledger(
        [
            {
                "id": "EV-1",
                "criterion_id": "AC-1",
                "status": "pass",
                "artifact_ref": "mcp-agent-mail/src/mcp_agent_mail/app.py",
                "test_or_locus": "identity regression",
                "observed_outcome": "exact receipt",
            }
        ],
        260,
    )
    assert len(module.json.dumps(evidence_rows, separators=(",", ":"))) <= 260
    assert evidence_rows[0]["artifact_ref"] == "mcp-agent-mail/src/mcp_agent_mail/app.py"
    assert "..." not in evidence_rows[0]["artifact_ref"]

    route_packet = module._attach_gate_execution_evidence(
        {"TASK": "route-growth-regression"},
        lane_id="lane-2",
        prior_route_receipts=[{"route": "x" * 5000} for _ in range(20)],
    )
    assert route_packet["GATE_EXECUTION_EVIDENCE"]["prior_lane_count"] == 20
    assert "prior_lane_route_receipts" not in route_packet["GATE_EXECUTION_EVIDENCE"]

    snapshot = module.snapshot_authoritative_grumpy_packet(result)
    assert "SOURCE_ARTIFACTS" not in snapshot
    grumpy = module.build_grumpy_packet(result, [], 1_800, 500, 120)
    assert "SOURCE_ARTIFACTS" not in grumpy

    original_runtime_root = module.RUNTIME_ROOT
    try:
        module.RUNTIME_ROOT = Path("/tmp/red-team-runtime-root-test")
        assert module.resolve_runtime_path(
            "{{RUNTIME_ROOT}}/prompts/adversarial.md",
            default="/unused/default.md",
        ) == Path("/tmp/red-team-runtime-root-test/prompts/adversarial.md")
        assert module.resolve_runtime_path(
            "/absolute/prompt.md", default="/unused/default.md"
        ) == Path("/absolute/prompt.md")
    finally:
        module.RUNTIME_ROOT = original_runtime_root

    # A lane-budget/preflight exception after pointer creation must preserve
    # the original failure while deleting and verifying its temporary record.
    pointer = {
        "memory_id": "preflight-orphan-regression",
        "entry_id": "preflight-orphan-regression",
        "record_kind": "temporary_review_evidence",
        "canonical": False,
    }
    registry = module._CREATED_TEMP_EVIDENCE_POINTERS
    registry.clear()
    cleanup_calls = []
    module.write_temporary_evidence_record = lambda _packet: dict(pointer)
    module.verify_temporary_evidence_pointer = lambda _pointer: None
    module.full_artifacts_transport_attestation = lambda _packet: None
    module.purge_temporary_evidence_pointers = lambda pointers: (
        cleanup_calls.append([item["memory_id"] for item in pointers])
        or ["preflight-orphan-regression"]
    )

    def fail_after_pointer_creation():
        module.ensure_temporary_evidence_pointer(
            {"FULL_ARTIFACTS": [{"path": "src/example.py", "content": "source bytes"}]},
            800,
        )
        raise ValueError("review packet preflight failed")

    try:
        module.run_with_temporary_evidence_cleanup(fail_after_pointer_creation)
    except ValueError as exc:
        assert str(exc) == "review packet preflight failed"
    else:
        raise AssertionError("preflight failure was swallowed")
    assert cleanup_calls == [["preflight-orphan-regression"]]
    assert registry == []

    module.ensure_temporary_evidence_pointer(
        {"FULL_ARTIFACTS": [{"path": "src/example.py", "content": "source bytes"}]},
        800,
    )
    receipt = module.cleanup_created_temporary_evidence_pointers()
    assert receipt == {
        "status": "ok",
        "deleted_record_count": 1,
        "pointer_ids": ["preflight-orphan-regression"],
    }
    assert registry == []

    # Concurrent normal/error cleanup must not issue duplicate exact deletes.
    module.ensure_temporary_evidence_pointer(
        {"FULL_ARTIFACTS": [{"path": "src/example.py", "content": "source bytes"}]},
        800,
    )
    cleanup_started = module.threading.Event()
    allow_cleanup_to_finish = module.threading.Event()
    concurrent_cleanup_calls = []
    cleanup_results = []

    def blocking_cleanup(pointers):
        concurrent_cleanup_calls.append([item["memory_id"] for item in pointers])
        cleanup_started.set()
        assert allow_cleanup_to_finish.wait(2), "cleanup test did not release its blocked worker"
        return ["preflight-orphan-regression"]

    module.purge_temporary_evidence_pointers = blocking_cleanup
    first_cleanup = module.threading.Thread(
        target=lambda: cleanup_results.append(module.cleanup_created_temporary_evidence_pointers())
    )
    second_cleanup = module.threading.Thread(
        target=lambda: cleanup_results.append(module.cleanup_created_temporary_evidence_pointers())
    )
    first_cleanup.start()
    assert cleanup_started.wait(2), "first cleanup did not enter the purge routine"
    second_cleanup.start()
    allow_cleanup_to_finish.set()
    first_cleanup.join(2)
    second_cleanup.join(2)
    assert not first_cleanup.is_alive() and not second_cleanup.is_alive()
    assert len(concurrent_cleanup_calls) == 1
    assert sorted(item["status"] for item in cleanup_results) == ["not_needed", "ok"]
    assert registry == []

    # The pointer is registered before its first readback verification, so a
    # verification failure still reaches the exception cleanup path.
    registry.clear()
    verification_calls = []

    def fail_first_pointer_verification(_pointer):
        verification_calls.append("verify")
        if len(verification_calls) == 1:
            raise ValueError("pointer readback verification failed")

    module.verify_temporary_evidence_pointer = fail_first_pointer_verification
    cleanup_calls.clear()
    module.purge_temporary_evidence_pointers = lambda pointers: (
        cleanup_calls.append([item["memory_id"] for item in pointers])
        or ["preflight-orphan-regression"]
    )
    try:
        module.run_with_temporary_evidence_cleanup(
            lambda: module.ensure_temporary_evidence_pointer(
                {"FULL_ARTIFACTS": [{"path": "src/example.py", "content": "source bytes"}]},
                800,
            )
        )
    except ValueError as exc:
        assert str(exc) == "pointer readback verification failed"
    else:
        raise AssertionError("pointer verification failure was swallowed")
    assert cleanup_calls == [["preflight-orphan-regression"]]
    assert registry == []

    registry.clear()
    module.write_temporary_evidence_record = lambda _packet: dict(pointer)
    module.purge_temporary_evidence_pointers = lambda _pointers: (_ for _ in ()).throw(
        OSError("Memory Fabric unavailable")
    )
    try:
        module.run_with_temporary_evidence_cleanup(fail_after_pointer_creation)
    except ValueError as exc:
        assert str(exc) == "review packet preflight failed"
        assert any("Memory Fabric unavailable" in note for note in getattr(exc, "__notes__", []))
    else:
        raise AssertionError("preflight failure was swallowed when cleanup also failed")
    assert registry == [pointer], "failed cleanup must retain its exact retry identity"
    registry.clear()
    print("source-complete-pointer: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
