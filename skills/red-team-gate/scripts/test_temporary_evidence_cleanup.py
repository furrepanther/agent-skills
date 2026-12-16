#!/usr/bin/env python3
"""Regression tests for exact, fail-closed temporary evidence cleanup."""

from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
ENTRYPOINT = ROOT / "bin" / "primus-general-code-review"
loader = importlib.machinery.SourceFileLoader("temporary_evidence_cleanup", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)


def _pointer(memory_id: str, *, created: bool = True) -> dict:
    return {
        "memory_id": memory_id,
        "entry_id": memory_id,
        "record_kind": "temporary_review_evidence",
        "verified": True,
        "canonical": False,
        "retention_verified": True,
        "content_sha256": "a" * 64,
        "packet_sha256": "b" * 64,
        "source_packet_sha256": "b" * 64,
        "purge_after_utc": "2026-12-17T00:00:00Z",
        "created_by_current_run": created,
        "lookup": {"query": memory_id, "force_exact": False},
    }


def main() -> int:
    saved_operation_timeout = os.environ.get("ANTIGRAVITY_MEM0_CUD_OP_TIMEOUT_S")
    saved_delete_timeout = os.environ.get("ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S")
    try:
        os.environ["ANTIGRAVITY_MEM0_CUD_OP_TIMEOUT_S"] = "240"
        os.environ.pop("ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S", None)
        assert gate.resolve_memory_delete_http_timeout_s() == 270
        os.environ["ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S"] = "240"
        try:
            gate.resolve_memory_delete_http_timeout_s()
        except ValueError:
            pass
        else:
            raise AssertionError("delete HTTP timeout at or below the operation timeout was accepted")
        os.environ["ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S"] = "inf"
        try:
            gate.resolve_memory_delete_http_timeout_s()
        except ValueError:
            pass
        else:
            raise AssertionError("non-finite delete HTTP timeout was accepted")
    finally:
        if saved_operation_timeout is None:
            os.environ.pop("ANTIGRAVITY_MEM0_CUD_OP_TIMEOUT_S", None)
        else:
            os.environ["ANTIGRAVITY_MEM0_CUD_OP_TIMEOUT_S"] = saved_operation_timeout
        if saved_delete_timeout is None:
            os.environ.pop("ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S", None)
        else:
            os.environ["ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S"] = saved_delete_timeout

    # The gate's shared local lock is held for the entire temporary pointer
    # lifetime and is owner-only, no-follow, and a regular file.
    fd, lock_path = gate.acquire_temporary_evidence_run_lock()
    try:
        info = os.stat(lock_path, follow_symlinks=False)
        assert stat.S_ISREG(info.st_mode)
        assert info.st_uid == os.geteuid()
        assert stat.S_IMODE(info.st_mode) == 0o600
    finally:
        gate.release_temporary_evidence_run_lock(fd)

    pointer = _pointer("cleanup-success")
    deleted_calls = []
    old_verify = gate.verify_temporary_evidence_pointer
    old_purge = gate.purge_temporary_evidence_pointers
    old_purge_verified = gate._purge_verified_temporary_evidence_refs
    try:
        gate.verify_temporary_evidence_pointer = lambda _pointer: None
        gate._purge_verified_temporary_evidence_refs = lambda references, *, max_records: (
            deleted_calls.append((references, max_records)) or {
                "deleted_memory_ids": [reference["memory_id"] for reference in references],
                "already_absent_memory_ids": [],
                "confirmed_absent_after_ambiguous_delete": [],
            }
        )
        receipt_path = Path(f"/tmp/rtg-cleanup-success-{os.getpid()}.json")
        receipt = gate.finalize_temporary_evidence_cleanup(pointer, receipt_path)
    finally:
        gate.verify_temporary_evidence_pointer = old_verify
        gate._purge_verified_temporary_evidence_refs = old_purge_verified
    assert receipt["status"] == "pass"
    assert receipt["active_pointer_check"] == "pass"
    assert receipt["post_delete_check"] == "pass"
    assert receipt["recursive_tree_check"] == "pass"
    assert receipt["recursive_tree_entry_count"] == 0
    assert receipt["deleted_memory_ids"] == [pointer["memory_id"]]
    assert receipt["receipt_sha256_full"] == hashlib.sha256(
        json.dumps({k: v for k, v in receipt.items() if k != "receipt_sha256_full"},
                   ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert deleted_calls and deleted_calls[0][1] == gate.MAX_TEMP_EVIDENCE_CHUNKS + 1
    assert json.loads(receipt_path.read_text())["receipt_sha256_full"] == receipt["receipt_sha256_full"]

    # A pointer reconciled from an earlier transaction is retained rather than
    # purged while another process could still rely on it.
    reused = _pointer("cleanup-reused", created=False)
    gate.purge_temporary_evidence_pointers = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("reused pointer must not be deleted")
    )
    try:
        reused_receipt = gate.finalize_temporary_evidence_cleanup(
            reused, Path(f"/tmp/rtg-cleanup-reused-{os.getpid()}.json")
        )
    finally:
        gate.purge_temporary_evidence_pointers = old_purge
    assert reused_receipt["status"] == "failed"
    assert "predates this run" in reused_receipt["error"]
    assert reused_receipt["active_review_references_released"] is True

    # On exceptional exit the atexit hook records the failure but does not
    # delete a pointer while reviewer-reference release is unproven.
    abandoned = _pointer("cleanup-abandoned")
    abandoned_path = Path(f"/tmp/rtg-cleanup-abandoned-{os.getpid()}.json")
    gate.register_temporary_evidence_cleanup(abandoned, abandoned_path)
    gate.verify_temporary_evidence_pointer = lambda _pointer: None
    gate.purge_temporary_evidence_pointers = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("unreleased pointer must not be deleted at interpreter exit")
    )
    try:
        gate.cleanup_unfinalized_temporary_evidence_at_exit()
    finally:
        gate.verify_temporary_evidence_pointer = old_verify
        gate.purge_temporary_evidence_pointers = old_purge
    abandoned_receipt = json.loads(abandoned_path.read_text())
    assert abandoned_receipt["status"] == "failed"
    assert abandoned_receipt["active_review_references_released"] is False
    assert "did not prove reviewer references were released" in abandoned_receipt["error"]

    # A manifest remains cleanable after an earlier timed-out delete removed a
    # child. Proven absence is recorded separately; only still-present records
    # are sent to the delete endpoint.
    chunked_pointer = _pointer("cleanup-parent")
    chunked_pointer["storage_format"] = gate.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA
    chunked_pointer["chunk_count"] = 2
    verified_refs = [
        {"memory_id": "cleanup-child-already-absent", "entry_id": "cleanup-child-already-absent", "_already_absent": True},
        {"memory_id": "cleanup-child-present", "entry_id": "cleanup-child-present", "_already_absent": False},
    ]
    deleted_ids = []
    saved_pointer_record = gate._verified_temporary_evidence_pointer_record
    saved_read_manifest = gate._read_chunk_manifest
    saved_delete = gate._delete_temporary_evidence_record
    try:
        gate._verified_temporary_evidence_pointer_record = lambda _pointer: ({}, {}, "b" * 64)
        gate._read_chunk_manifest = lambda *args, **kwargs: ("", verified_refs)
        gate._delete_temporary_evidence_record = lambda *, memory_id, entry_id, reason: deleted_ids.append(memory_id)
        purge_result = gate.purge_temporary_evidence_pointers([chunked_pointer])
    finally:
        gate._verified_temporary_evidence_pointer_record = saved_pointer_record
        gate._read_chunk_manifest = saved_read_manifest
        gate._delete_temporary_evidence_record = saved_delete
    assert deleted_ids == ["cleanup-child-present", "cleanup-parent"]
    assert purge_result["deleted_memory_ids"] == deleted_ids
    assert purge_result["already_absent_memory_ids"] == ["cleanup-child-already-absent"]

    # If a delete response fails but both read planes prove absence, preserve
    # the result as an ambiguous-response absence instead of retrying a write.
    ambiguous_pointer = _pointer("cleanup-ambiguous")
    saved_verify = gate.verify_temporary_evidence_pointer
    saved_assert_absent = gate._assert_temporary_evidence_record_absent
    try:
        gate.verify_temporary_evidence_pointer = lambda _pointer: None
        gate._delete_temporary_evidence_record = lambda **_kwargs: (_ for _ in ()).throw(
            TimeoutError("simulated client timeout")
        )
        gate._assert_temporary_evidence_record_absent = lambda *_args: None
        ambiguous_result = gate.purge_temporary_evidence_pointers([ambiguous_pointer])
    finally:
        gate.verify_temporary_evidence_pointer = saved_verify
        gate._delete_temporary_evidence_record = saved_delete
        gate._assert_temporary_evidence_record_absent = saved_assert_absent
    assert ambiguous_result["deleted_memory_ids"] == []
    assert ambiguous_result["confirmed_absent_after_ambiguous_delete"] == ["cleanup-ambiguous"]

    # The cleanup request must not inherit the short general API timeout.
    saved_api_json = gate._memory_api_json
    saved_assert_absent = gate._assert_temporary_evidence_record_absent
    timeout_seen = []
    try:
        gate._memory_api_json = lambda path, payload, *, timeout=None: (
            timeout_seen.append((path, timeout))
            or {"result": {"found": True, "deleted": True}}
        )
        gate._assert_temporary_evidence_record_absent = lambda *_args: None
        gate._delete_temporary_evidence_record(
            memory_id="cleanup-timeout", entry_id="cleanup-timeout", reason="test"
        )
    finally:
        gate._memory_api_json = saved_api_json
        gate._assert_temporary_evidence_record_absent = saved_assert_absent
    assert timeout_seen == [("/memory/delete", gate.MEMORY_DELETE_HTTP_TIMEOUT_S)]

    # The shared request helper must pass its explicit timeout to urllib.
    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b'{"ok":true}'

    saved_urlopen = gate.urllib.request.urlopen
    urllib_timeout_seen = []
    try:
        gate.urllib.request.urlopen = lambda request, *, timeout: (
            urllib_timeout_seen.append(timeout) or _Response()
        )
        assert gate._memory_api_json("/health", {}, timeout=7.5) == {"ok": True}
    finally:
        gate.urllib.request.urlopen = saved_urlopen
    assert urllib_timeout_seen == [7.5]

    # An unresolved delete outcome stops the sequence before another record is
    # mutated; a caller must resume only after exact state is readable.
    unresolved_pointer = _pointer("cleanup-unresolved-parent")
    unresolved_pointer["storage_format"] = gate.TEMP_EVIDENCE_CHUNK_MANIFEST_SCHEMA
    unresolved_refs = [
        {"memory_id": "cleanup-unresolved-child", "entry_id": "cleanup-unresolved-child", "_already_absent": False},
    ]
    unresolved_calls = []
    saved_pointer_record = gate._verified_temporary_evidence_pointer_record
    saved_read_manifest = gate._read_chunk_manifest
    saved_delete = gate._delete_temporary_evidence_record
    saved_assert_absent = gate._assert_temporary_evidence_record_absent
    try:
        gate._verified_temporary_evidence_pointer_record = lambda _pointer: ({}, {}, "b" * 64)
        gate._read_chunk_manifest = lambda *args, **kwargs: ("", unresolved_refs)
        gate._delete_temporary_evidence_record = lambda *, memory_id, entry_id, reason: (
            unresolved_calls.append(memory_id)
            or (_ for _ in ()).throw(TimeoutError("simulated unresolved timeout"))
        )
        gate._assert_temporary_evidence_record_absent = lambda *_args: (_ for _ in ()).throw(
            RuntimeError("exact state is not available")
        )
        try:
            gate.purge_temporary_evidence_pointers([unresolved_pointer])
        except RuntimeError as exc:
            assert "outcome is unresolved" in str(exc)
        else:
            raise AssertionError("uncertain delete outcome did not stop cleanup")
    finally:
        gate._verified_temporary_evidence_pointer_record = saved_pointer_record
        gate._read_chunk_manifest = saved_read_manifest
        gate._delete_temporary_evidence_record = saved_delete
        gate._assert_temporary_evidence_record_absent = saved_assert_absent
    assert unresolved_calls == ["cleanup-unresolved-child"]

    # A cleanup attempt with unresolved exact state remains retryable in the
    # same run. It reconciles the pointer and manifest again before retrying.
    retry_pointer = _pointer("cleanup-retry")
    retry_path = Path(f"/tmp/rtg-cleanup-retry-{os.getpid()}.json")
    retry_calls = []
    saved_verify_pointer = gate.verify_temporary_evidence_pointer
    saved_purge_verified = gate._purge_verified_temporary_evidence_refs
    saved_assert_absent = gate._assert_temporary_evidence_record_absent
    try:
        gate.verify_temporary_evidence_pointer = lambda _pointer: None
        gate._assert_temporary_evidence_record_absent = lambda *_args: (_ for _ in ()).throw(
            RuntimeError("record remains present")
        )

        def _retry_cleanup(references, *, max_records):
            retry_calls.append([reference["memory_id"] for reference in references])
            if len(retry_calls) == 1:
                raise RuntimeError("transient delete failure")
            return {
                "deleted_memory_ids": [reference["memory_id"] for reference in references],
                "already_absent_memory_ids": [],
                "confirmed_absent_after_ambiguous_delete": [],
            }

        gate._purge_verified_temporary_evidence_refs = _retry_cleanup
        first_retry_receipt = gate.finalize_temporary_evidence_cleanup(retry_pointer, retry_path)
        second_retry_receipt = gate.finalize_temporary_evidence_cleanup(retry_pointer, retry_path)
    finally:
        gate.verify_temporary_evidence_pointer = saved_verify_pointer
        gate._purge_verified_temporary_evidence_refs = saved_purge_verified
        gate._assert_temporary_evidence_record_absent = saved_assert_absent
    assert first_retry_receipt["status"] == "failed"
    assert second_retry_receipt["status"] == "pass"
    assert retry_calls == [["cleanup-retry"], ["cleanup-retry"]]

    partial = {
        "memory_id": "partial-child",
        "entry_id": "partial-entry",
        "envelope_sha256": "c" * 64,
    }
    partial_cleanup_calls = []
    saved_partial_hooks = {
        "split": gate._split_temporary_evidence_content,
        "find": gate._find_temporary_evidence_by_packet,
        "source": gate.temporary_evidence_source_metadata,
        "write": gate._write_chunked_temporary_evidence_record,
        "purge": gate.purge_partial_temporary_evidence,
    }
    try:
        gate._split_temporary_evidence_content = lambda _content: ["chunk-a", "chunk-b"]
        gate._find_temporary_evidence_by_packet = lambda **_kwargs: None
        gate.temporary_evidence_source_metadata = lambda _packet: ("Datacube", "Datacube / cleanup test")
        gate._write_chunked_temporary_evidence_record = lambda **_kwargs: (
            _ for _ in ()
        ).throw(gate.MemoryFabricPartialEvidenceError(
            child_refs=[partial], purge_after_utc="2026-12-17T00:00:00Z", detail="manifest write failed"
        ))
        gate.purge_partial_temporary_evidence = lambda refs, **_kwargs: (
            partial_cleanup_calls.append(refs) or [partial["memory_id"]]
        )
        try:
            gate.write_temporary_evidence_record({
                "TASK": "partial-write cleanup regression",
                "PROVENANCE": {"repo_or_scope": "cleanup test"},
            })
        except gate.MemoryFabricPartialEvidenceError as exc:
            assert "verified bounded cleanup removed all 1 partial children" in str(exc)
        else:
            raise AssertionError("partial evidence write did not remain a reported failure")
    finally:
        gate._split_temporary_evidence_content = saved_partial_hooks["split"]
        gate._find_temporary_evidence_by_packet = saved_partial_hooks["find"]
        gate.temporary_evidence_source_metadata = saved_partial_hooks["source"]
        gate._write_chunked_temporary_evidence_record = saved_partial_hooks["write"]
        gate.purge_partial_temporary_evidence = saved_partial_hooks["purge"]
    assert partial_cleanup_calls and partial_cleanup_calls[0][0]["memory_id"] == "partial-child"

    decision, reasons = gate.final_review_decision(
        blocking_sdlc=False,
        insufficient_sdlc=False,
        failed_sdlc=False,
        grumpy_returncode=0,
        grumpy_parse_error="",
        grumpy_route_receipts_valid=True,
        grumpy_decision="no_blocking_defect_found",
        grumpy_blocking_findings=0,
        failed_inline_doc=False,
        failed_cleanup=True,
    )
    assert decision == "insufficient_evidence"
    assert any("cleanup" in reason for reason in reasons)

    for path in (
        receipt_path,
        Path(f"/tmp/rtg-cleanup-reused-{os.getpid()}.json"),
        abandoned_path,
        retry_path,
    ):
        path.unlink(missing_ok=True)

    print("temporary-evidence-cleanup: pass (operation-aware timeout, resumable exact deletion, truthful receipts, partial-write cleanup, reuse protection, exceptional exit, decision gate)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
