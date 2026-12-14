"""Oversized review evidence must fail before touching Memory Fabric."""

import importlib.util
import sys
from pathlib import Path

import pytest


fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("pointer_capacity_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate

builder_path = Path(__file__).with_name("review_packet_builder.py")
builder_spec = importlib.util.spec_from_file_location("packet_builder_capacity", builder_path)
builder = importlib.util.module_from_spec(builder_spec)
sys.modules[builder_spec.name] = builder
builder_spec.loader.exec_module(builder)


def test_oversized_packet_stops_before_lookup_or_write(monkeypatch):
    monkeypatch.setattr(gate, "MAX_TEMP_EVIDENCE_CHUNKS", 1)
    monkeypatch.setattr(gate, "TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_CHARS", 32)
    monkeypatch.setattr(gate, "TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_UTF8_BYTES", 32)
    calls = []
    monkeypatch.setattr(gate, "_find_temporary_evidence_by_packet", lambda **kwargs: calls.append("lookup"))
    monkeypatch.setattr(gate, "_common_mcp_memory_call", lambda *args, **kwargs: calls.append("write"))

    with pytest.raises(ValueError, match="bounded chunk manifest capacity"):
        gate.write_temporary_evidence_record({"content": "x" * 100})

    assert calls == []


def test_builder_default_matches_runtime_chunked_storage_capacity():
    assert builder.DEFAULT_STORAGE_LIMIT == (
        gate.MAX_TEMP_EVIDENCE_CHUNKS * gate.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_UTF8_BYTES
    )


def test_exact_maximum_chunked_packet_fits_but_next_byte_fails():
    content = "x" * (
        gate.TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_CHARS * gate.MAX_TEMP_EVIDENCE_CHUNKS
    )
    chunks = gate._split_temporary_evidence_content(content)
    assert len(chunks) == gate.MAX_TEMP_EVIDENCE_CHUNKS
    with pytest.raises(ValueError, match="bounded chunk manifest capacity"):
        gate._split_temporary_evidence_content(content + "x")


def test_in_bound_packet_can_still_reuse_existing_evidence(monkeypatch):
    existing = {"memory_id": "existing", "purge_after_utc": "2026-12-20T00:00:00Z"}
    calls = []
    monkeypatch.setattr(gate, "_find_temporary_evidence_by_packet", lambda **kwargs: calls.append(kwargs) or existing)
    monkeypatch.setattr(gate, "_common_mcp_memory_call", lambda *args, **kwargs: pytest.fail("unexpected write"))

    reused = gate.write_temporary_evidence_record({"content": "small"})
    assert reused == {**existing, "created_by_current_run": False}
    assert reused is not existing
    assert len(calls) == 1
