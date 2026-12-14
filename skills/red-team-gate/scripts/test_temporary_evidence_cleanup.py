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
    try:
        gate.verify_temporary_evidence_pointer = lambda _pointer: None
        gate.purge_temporary_evidence_pointers = lambda pointers, **kwargs: (
            deleted_calls.append((pointers, kwargs)) or [pointer["memory_id"]]
        )
        receipt_path = Path(f"/tmp/rtg-cleanup-success-{os.getpid()}.json")
        receipt = gate.finalize_temporary_evidence_cleanup(pointer, receipt_path)
    finally:
        gate.verify_temporary_evidence_pointer = old_verify
        gate.purge_temporary_evidence_pointers = old_purge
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
    assert deleted_calls and deleted_calls[0][1]["max_records"] == gate.MAX_TEMP_EVIDENCE_CHUNKS + 1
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
    assert "did not prove reviewer references were released" in abandoned_receipt["error"]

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

    for path in (receipt_path, Path(f"/tmp/rtg-cleanup-reused-{os.getpid()}.json"), abandoned_path):
        path.unlink(missing_ok=True)

    print("temporary-evidence-cleanup: pass (exact deletion, partial-write cleanup, reuse protection, exceptional exit, decision gate)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
