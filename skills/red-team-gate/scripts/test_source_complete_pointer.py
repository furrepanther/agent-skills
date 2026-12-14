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
        assert len(exact_requests) == 2
        assert exact_requests[0][0] == "/search"
        assert exact_requests[0][1]["force_exact"] is True
        assert exact_requests[0][1]["query"] == "b" * 64
        assert exact_requests[1][1]["query"] == "TEMP review evidence idempotency regression"
    finally:
        module._memory_api_json = saved_memory_api_json
        module._common_mcp_memory_call = saved_common_mcp_memory_call

    # A digest-bound exact metadata hit is already sufficient to recover a
    # candidate pointer. Do not route that success through the legacy MCP /
    # Chroma reader, and preserve chunk-manifest fields needed for later exact
    # page verification.
    exact_requests = []
    mcp_calls = []
    existing_metadata = {
        "temporary": True,
        "canonical": False,
        "record_kind": "temporary_review_evidence",
        "retention_verified": True,
        "content_sha256": "a" * 64,
        "packet_sha256": "b" * 64,
        "purge_after_utc": "2026-12-17T00:00:00Z",
        "storage_format": module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA,
        "chunk_count": 3,
        "manifest_content_sha256": "c" * 64,
    }
    module._memory_api_json = lambda path, payload: (
        exact_requests.append((path, dict(payload)))
        or {
            "status": "ok",
            "count": 1,
            "total_available": 1,
            "results": [{"memory_id": "lg-existing-manifest", "metadata": existing_metadata}],
        }
    )
    module._common_mcp_memory_call = lambda *_args, **_kwargs: (
        mcp_calls.append(True)
        or (_ for _ in ()).throw(RuntimeError("legacy content route unavailable"))
    )
    try:
        recovered = module._find_temporary_evidence_by_packet(
            title="TEMP review evidence idempotency regression",
            content_sha256="a" * 64,
            packet_sha256="b" * 64,
        )
        assert recovered is not None
        assert recovered["memory_id"] == "lg-existing-manifest"
        assert recovered["source_packet_sha256"] == "b" * 64
        assert recovered["storage_format"] == module.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA
        assert recovered["chunk_count"] == 3
        assert recovered["manifest_content_sha256"] == "c" * 64
        assert exact_requests and exact_requests[0][1]["force_exact"] is True
        assert exact_requests[0][1]["query"] == "b" * 64
        assert mcp_calls == []
    finally:
        module._memory_api_json = saved_memory_api_json
        module._common_mcp_memory_call = saved_common_mcp_memory_call

    # If exact search returns unrelated candidates and the content lookup is
    # unavailable, the result is ambiguous, not an authoritative absence.
    module._memory_api_json = lambda *_args, **_kwargs: {
        "status": "ok",
        "count": 1,
        "total_available": 1,
        "results": [{"memory_id": "unrelated", "metadata": {}}],
    }
    module._common_mcp_memory_call = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        RuntimeError("legacy content route unavailable")
    )
    try:
        try:
            module._find_temporary_evidence_by_packet(
                title="TEMP review evidence ambiguous lookup regression",
                content_sha256="d" * 64,
                packet_sha256="e" * 64,
            )
        except RuntimeError as exc:
            assert "refusing to treat the packet as absent" in str(exc)
        else:
            raise AssertionError("unavailable content lookup was treated as packet absence")
    finally:
        module._memory_api_json = saved_memory_api_json
        module._common_mcp_memory_call = saved_common_mcp_memory_call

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

    # An inline-only packet above the default lane tier must not be persisted
    # as a pointer that can never hydrate FULL_ARTIFACTS. Use the validated
    # larger inline tier or fail before writing any Memory Fabric record.
    saved_writer = module.write_temporary_evidence_record
    module.write_temporary_evidence_record = lambda _packet: (_ for _ in ()).throw(
        AssertionError("invalid pointer preflight wrote to Memory Fabric")
    )
    try:
        inline = {"TASK": "x" * 20_000, "PROVENANCE": {}}
        assert module.ensure_temporary_evidence_pointer(inline, 12_000) == inline
        oversized = {"TASK": "x" * 70_000, "PROVENANCE": {}}
        try:
            module.ensure_temporary_evidence_pointer(oversized, 12_000)
        except ValueError as exc:
            assert "FULL_ARTIFACTS" in str(exc)
        else:
            raise AssertionError("oversized inline evidence was accepted")
        forced = {"TASK": "small", "PROVENANCE": {"require_temporary_evidence_pointer": True}}
        try:
            module.ensure_temporary_evidence_pointer(forced, 12_000)
        except ValueError as exc:
            assert "FULL_ARTIFACTS" in str(exc)
        else:
            raise AssertionError("unhydratable forced pointer was accepted")
    finally:
        module.write_temporary_evidence_record = saved_writer

    content = "source-bytes\n" + ("x" * 20_000)
    digest = module._source_content_sha256(content, "repo/example.py")
    artifact = {
        "path": "repo/example.py",
        "content": content,
        "file_sha256_full": digest,
        "size_bytes": len(content.encode("utf-8")),
    }
    inline_full = {
        "TASK": "inline source", "PROVENANCE": {},
        "FULL_ARTIFACTS": [artifact], "SOURCE_ARTIFACTS": [artifact],
    }
    _, inline_delivery = module._source_artifacts_from_full_artifacts(inline_full)
    inline_full["PROVENANCE"]["source_delivery"] = inline_delivery
    assert module.require_inline_grumpy_source(inline_full, 12_000) == 12_000

    # A provenance projection must retain the exact attestation when complete
    # inline source bytes are still present. Regression: a 760-character
    # provenance budget previously discarded the 780-character attestation,
    # and the child correctly rejected the now-unverifiable source bytes.
    compaction_artifacts = []
    for index in range(6):
        path = f"repo/inline-{index}.py"
        source = f"print({index})\n"
        compaction_artifacts.append({
            "path": path,
            "content": source,
            "file_sha256_full": module._source_content_sha256(source, path),
            "size_bytes": len(source.encode("utf-8")),
        })
    compaction_packet = {"FULL_ARTIFACTS": compaction_artifacts, "PROVENANCE": {}}
    projected_artifacts, compaction_delivery = module._source_artifacts_from_full_artifacts(
        compaction_packet
    )
    assert projected_artifacts is not None and compaction_delivery is not None
    assert len(json.dumps(compaction_delivery, ensure_ascii=True, separators=(",", ":"))) > 760
    compaction_provenance = {
        "repo_or_scope": "source-delivery compaction regression",
        "base_revision": "a" * 40,
        "provenance_verified": True,
        "complete_packet": True,
        "artifact_refs": [item["path"] for item in compaction_artifacts],
        "source_delivery": compaction_delivery,
        "builder_version": "discardable bookkeeping",
    }
    compacted_provenance = module.compact_packet_section_for_key(
        "PROVENANCE", compaction_provenance, 760
    )
    assert compacted_provenance["source_delivery"] == compaction_delivery
    module.validate_source_artifact_delivery({
        "PROVENANCE": compacted_provenance,
        "SOURCE_ARTIFACTS": projected_artifacts,
    })
    tampered_provenance = module.deep_copy_json(compacted_provenance)
    tampered_provenance["source_delivery"]["source_artifacts_sha256"] = "0" * 64
    try:
        module.validate_source_artifact_delivery({
            "PROVENANCE": tampered_provenance,
            "SOURCE_ARTIFACTS": projected_artifacts,
        })
    except ValueError as exc:
        assert "attestation does not match" in str(exc)
    else:
        raise AssertionError("tampered source_delivery attestation was accepted")

    forced_complete = {
        **inline_full,
        "PROVENANCE": {"require_temporary_evidence_pointer": True},
    }
    assert module.require_inline_grumpy_source(forced_complete, 12_000) == 12_000
    try:
        module.require_inline_grumpy_source(
            {"PROVENANCE": {"require_temporary_evidence_pointer": True}}, 12_000
        )
    except ValueError as exc:
        assert "complete FULL_ARTIFACTS" in str(exc)
    else:
        raise AssertionError("unhydratable pointer-backed source was accepted")
    too_large = {**artifact, "content": "x" * 70_000}
    too_large["file_sha256_full"] = module._source_content_sha256(too_large["content"], too_large["path"])
    too_large["size_bytes"] = len(too_large["content"].encode("utf-8"))
    large_packet = {"TASK": "large", "PROVENANCE": {}, "FULL_ARTIFACTS": [too_large], "SOURCE_ARTIFACTS": [too_large]}
    _, large_delivery = module._source_artifacts_from_full_artifacts(large_packet)
    large_packet["PROVENANCE"]["source_delivery"] = large_delivery
    assert module.require_inline_grumpy_source(large_packet, 12_000) == 12_000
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
            "provenance_verified": True,
            "complete_packet": True,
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
    assert all(not packet.get("SOURCE_FILE_SAMPLES") for packet in lane_packets)
    assert all(
        packet["SOURCE_DELIVERY"]["source_file_sha256_full"]
        == packet["SOURCE_PAGES"][0]["file_sha256_full"]
        and packet["SOURCE_DELIVERY"]["changed_path_index_count"] == 1
        and packet["SOURCE_DELIVERY"]["source_file_role"] == "changed"
        and module._source_paths_from_diff(packet["DIFF_OR_FILES"]) == ["repo/example.py"]
        for packet in lane_packets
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
    tampered_path_index = module.deep_copy_json(lane_packets[0])
    tampered_path_index["DIFF_OR_FILES"] = ["repo/not-the-reviewed-file.py"]
    try:
        module.validate_source_review_page_delivery(tampered_path_index)
    except ValueError as exc:
        assert "path index" in str(exc)
    else:
        raise AssertionError("pointer-backed source page accepted a substituted path index")
    mismatched_manifest = module.deep_copy_json(result)
    mismatched_manifest["DIFF_OR_FILES"] = ["repo/not-the-reviewed-file.py"]
    try:
        module._source_page_path_index_packet(mismatched_manifest)
    except ValueError as exc:
        assert "changed and supporting" in str(exc)
    else:
        raise AssertionError("source-page compaction accepted a path index that omitted artifacts")
    supporting_text = "unchanged supporting context\n"
    supporting_artifact = {
        "path": "repo/support.py",
        "content": supporting_text,
        "file_sha256_full": module._source_content_sha256(supporting_text, "repo/support.py"),
        "size_bytes": len(supporting_text.encode("utf-8")),
    }
    supporting_packet = module.deep_copy_json(result)
    supporting_packet["FULL_ARTIFACTS"].append(supporting_artifact)
    supporting_packet["PROVENANCE"]["supporting_artifact_refs"] = ["repo/support.py"]
    supporting_packet["PROVENANCE"]["full_artifacts_transport"] = module.full_artifacts_transport_attestation(
        supporting_packet
    )
    supporting_pages = module._source_review_pages_from_artifacts(
        supporting_packet["FULL_ARTIFACTS"], page_bytes=400
    )
    support_page = next(page for page in supporting_pages if page["path"] == "repo/support.py")
    support_index_packet = module._source_page_path_index_packet(supporting_packet)
    assert module._source_paths_from_diff(support_index_packet["DIFF_OR_FILES"]) == ["repo/example.py"]
    support_page_packet = module._attach_source_review_page(
        support_index_packet,
        pointer=provenance["temporary_evidence_pointer"],
        source_page=support_page,
        source_samples=None,
        lane_id="source-supporting-context-regression",
    )
    module.validate_source_review_page_delivery(support_page_packet)
    assert support_page_packet["SOURCE_DELIVERY"]["source_file_role"] == "supporting"
    mismarked_support = module.deep_copy_json(support_page_packet)
    mismarked_support["SOURCE_DELIVERY"]["source_file_role"] = "changed"
    try:
        module.validate_source_review_page_delivery(mismarked_support)
    except ValueError as exc:
        assert "source-file role" in str(exc)
    else:
        raise AssertionError("supporting source page was accepted with a changed-file role")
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
    # A stored pointer without a delivered source page is not Grumpy evidence.
    try:
        module.build_grumpy_packet(result, [], 1_800, 500, 120)
    except ValueError as exc:
        assert "path-only evidence is not source" in str(exc)
    else:
        raise AssertionError("Grumpy accepted a pointer without source bytes")
    print("source-complete-pointer: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
