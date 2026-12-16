"""An impossible later lane must be detected before any review is dispatched."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

fixture_path = Path(__file__).with_name("test_grumpy_page_aggregation.py")
spec = importlib.util.spec_from_file_location("lane_preflight_fixture", fixture_path)
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)
gate = fixture.gate


def _packet(line_count):
    return {
        "TASK": "review source",
        "ACCEPTANCE_CRITERIA": ["source is correct"],
        "DIFF_OR_FILES": [{"path": "module.py", "diff": "def example():\n" + "    # source bytes 0123456789\n" * line_count}],
        "TESTS": ["T1|assertion=example is correct|covers=AC-001|status=PASS"],
        "EVIDENCE": [{"id": "e1", "criterion_id": "AC-001", "test_or_locus": "fixture",
                      "input_boundary": "fixture", "observed_outcome": "pass", "status": "pass",
                      "artifact_ref": "inline:test"}],
        "KNOWN_CONSTRAINTS": ["local only"], "OUT_OF_SCOPE": ["deployment"],
        "PROVENANCE": {"repo_or_scope": "fixture", "base_revision": "a" * 40,
                       "provenance_verified": True, "complete_packet": True},
    }


def _lanes():
    return [{"id": "qwen3_primary_adversarial_checker", "status": "enabled"},
            {"id": gate.SOLID_SNAKE_LANE_ID, "status": "enabled"}]


def test_small_source_fits_every_lane_without_dispatch():
    gate.preflight_all_lane_source_packets(
        _packet(2), _lanes(), 12288, source_pages=[], source_samples=[], source_samples_sha256="")


def test_solid_snake_oversize_stops_main_before_any_dispatch_or_output(tmp_path, monkeypatch):
    packet_path = tmp_path / "packet.json"
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "output" / "result.json"
    raw_dir = tmp_path / "raw"
    packet_path.write_text(json.dumps(_packet(500)))
    config_path.write_text(json.dumps({"lanes": _lanes()}))
    monkeypatch.setattr(gate, "gate_prompt_contract_errors", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_token_capacity", lambda *args: {})
    monkeypatch.setattr(gate, "validate_local_router_model_check_interface", lambda: {"status": "available"})
    dispatches = []
    monkeypatch.setattr(gate.subprocess, "run", lambda *args, **kwargs: dispatches.append(args))
    monkeypatch.setattr(sys, "argv", ["review", "--input", str(packet_path), "--config", str(config_path),
                                      "--output", str(output_path), "--raw-dir", str(raw_dir),
                                      "--disable-auto-superpowers", "--local"])
    with pytest.raises(SystemExit, match="before reviewer dispatch.*solid_snake"):
        gate.main()
    assert dispatches == []
    assert not output_path.exists() and not raw_dir.exists()


def test_solid_snake_uses_exact_bounded_focus_scopes_and_attested_route_coverage():
    source = "".join(f"def operation_{index}():\n    return {index}\n" for index in range(900))
    path = "mcp_agent_mail/src/mcp_agent_mail/bridge.py"
    artifact = {
        "path": path,
        "content": source,
        "file_sha256_full": gate._source_content_sha256(source, path),
        "size_bytes": len(source.encode("utf-8")),
    }
    original = _packet(2)
    original["ACCEPTANCE_CRITERIA"] = [{
        "criterion_id": "AC-001",
        "text": "The source operation preserves its declared acceptance behavior.",
    }]
    original["FULL_ARTIFACTS"] = [artifact]
    pointer_digest = "a" * 64
    pointer = {
        "memory_id": "memory-evidence-1",
        "source_packet_sha256": pointer_digest,
        "packet_sha256": pointer_digest,
        "verified": True,
        "retention_verified": True,
    }
    original["PROVENANCE"].update({
        "pointer_verified": True,
        "temporary_evidence_pointer": pointer,
    })
    original["PROVENANCE"]["full_artifacts_transport"] = gate.full_artifacts_transport_attestation(original)
    original["SOLID_SNAKE_FOCUS"] = {
        "schema": gate.SOLID_SNAKE_FOCUS_SCHEMA,
        "scopes": [
            {
                "scope_id": "auth-boundary",
                "intent": "Trace identity validation and authentication failure paths.",
                "criterion_ids": ["AC-001"],
                "excerpts": [{"path": path, "start_line": 1, "end_line": 24}],
            },
            {
                "scope_id": "recovery-path",
                "intent": "Check the adjacent recovery path for hidden duplicate effects.",
                "excerpts": [{"path": path, "start_line": 1200, "end_line": 1224}],
            },
        ],
    }

    packets = gate.solid_snake_focused_packets(original, gate.SOLID_SNAKE_PACKET_LIMIT)
    assert [packet["SOLID_SNAKE_SCOPE"]["scope_id"] for packet in packets] == [
        "auth-boundary", "recovery-path"
    ]
    for packet in packets:
        assert gate.checker_user_content_chars(packet) <= gate.SOLID_SNAKE_PACKET_LIMIT
        excerpt = packet["SOLID_SNAKE_SCOPE"]["excerpts"][0]
        assert excerpt["file_sha256_full"] == artifact["file_sha256_full"]
        assert excerpt["excerpt_sha256"] == gate.hashlib.sha256(
            "".join(source.splitlines(keepends=True)[excerpt["start_line"] - 1:excerpt["end_line"]]).encode()
        ).hexdigest()
        excerpt_content = "".join(
            source.splitlines(keepends=True)[excerpt["start_line"] - 1:excerpt["end_line"]]
        )
        assert packet["DIFF_OR_FILES"][0]["diff"] == excerpt_content
        assert "SOURCE_PAGES" not in packet
    assert packets[0]["ACCEPTANCE_CRITERIA"] == original["ACCEPTANCE_CRITERIA"]
    primary_pages = gate._source_review_pages_from_artifacts([artifact])
    lane_packets, lane_pages, selected_budget = gate.lane_packets_for_source_pages(
        original,
        gate.SOLID_SNAKE_PACKET_LIMIT,
        source_pages=primary_pages,
        pointer_already_verified=True,
        source_samples=None,
        source_samples_sha256="",
        lane_id=gate.SOLID_SNAKE_LANE_ID,
    )
    assert lane_pages == [None, None]
    assert [packet["SOLID_SNAKE_SCOPE"]["scope_id"] for packet in lane_packets] == [
        "auth-boundary", "recovery-path"
    ]
    assert selected_budget == gate.SOLID_SNAKE_PACKET_LIMIT

    manifest = gate._solid_snake_focus_manifest(original)["manifest"]
    def receipt(request_id, scope_id):
        return {
            "lane_id": gate.SOLID_SNAKE_LANE_ID,
            "route_evidence_present": True,
            "router_url": "http://127.0.0.1:11888/v1",
            "adapter_id": "primus-inference-router",
            "adapter_version": "router-contract-v1",
            "model_alias": gate.DEFAULT_GRUMPY_MODEL,
            "cloud_used": False,
            "direct_backend_used": False,
            "route_evidence_verified": True,
            "route_header_consistent": True,
            "router_input_integrity": "unchunked-v1",
            "request_id": request_id,
            "evidence_ref": "local:" + request_id,
            "source_page": gate.source_page_receipt(None),
            "focus_scope_id": scope_id,
        }

    coverage = {
        "coverage_mode": "focused_source_excerpts",
        "complete": True,
        "local_route_receipts_valid": True,
        "focus_manifest_sha256": manifest["manifest_sha256"],
        "expected_focus_scope_ids": ["auth-boundary", "recovery-path"],
        "covered_focus_scope_ids": ["auth-boundary", "recovery-path"],
        "expected_route_receipt_count": 2,
    }
    receipts = [receipt("req-1", "auth-boundary"), receipt("req-2", "recovery-path")]
    assert gate.solid_snake_scope_receipts_cover_manifest(coverage, receipts, manifest)
    assert not gate.solid_snake_scope_receipts_cover_manifest(coverage, receipts[:1], manifest)


def test_oversized_source_scope_fails_before_temporary_pointer_write(monkeypatch):
    source = "x" * 13000 + "\n"
    path = "module.py"
    artifact = {
        "path": path,
        "content": source,
        "file_sha256_full": gate._source_content_sha256(source, path),
        "size_bytes": len(source.encode("utf-8")),
    }
    original = _packet(2)
    original["FULL_ARTIFACTS"] = [artifact]
    original["SOLID_SNAKE_FOCUS"] = {
        "schema": gate.SOLID_SNAKE_FOCUS_SCHEMA,
        "scopes": [{
            "scope_id": "oversized-source",
            "intent": "Review the exact source bytes under the Solid Snake lane ceiling.",
            "criterion_ids": [],
            "excerpts": [{"path": path, "start_line": 1, "end_line": 1}],
        }],
    }
    original["PROVENANCE"]["require_temporary_evidence_pointer"] = True

    def unexpected_pointer_write(*_args, **_kwargs):
        pytest.fail("source-size preflight attempted a temporary evidence write")

    monkeypatch.setattr(gate, "write_temporary_evidence_record", unexpected_pointer_write)

    with pytest.raises(ValueError, match="Solid Snake focused scope oversized-source requires"):
        gate.preflight_all_lane_source_packets_before_pointer(
            original,
            [{"id": gate.SOLID_SNAKE_LANE_ID, "status": "enabled"}],
            gate.SOLID_SNAKE_PACKET_LIMIT,
        )

    assert "temporary_evidence_pointer" not in original["PROVENANCE"]


def test_source_page_preflight_rejects_missing_pointer_instead_of_skipping_bytes():
    with pytest.raises(ValueError, match="verified, retained evidence pointer"):
        gate.preflight_all_lane_source_packets(
            _packet(2), _lanes(), gate.SOLID_SNAKE_PACKET_LIMIT,
            source_pages=[{"page_index": 0}], source_samples=[], source_samples_sha256="",
        )


def test_pointer_sizing_uses_pointer_transport_after_grumpy_source_projection():
    source = "def example():\n    return 'complete source bytes'\n"
    path = "module.py"
    artifact = {
        "path": path,
        "content": source,
        "file_sha256_full": gate._source_content_sha256(source, path),
        "size_bytes": len(source.encode("utf-8")),
    }
    original = _packet(2)
    original["FULL_ARTIFACTS"] = [artifact]
    original["SOURCE_ARTIFACTS"] = [artifact]
    original["PROVENANCE"]["require_temporary_evidence_pointer"] = True
    original["PROVENANCE"]["source_delivery"] = {
        "transport": "inline_complete_bytes",
        "complete_bytes_stored": True,
        "inline_bytes_in_lane": True,
    }

    # This is the state immediately before pointer sizing in main(): Grumpy's
    # source projection exists, but all SDLC source pages will use the verified
    # temporary pointer and must be preflighted as pointer-backed.
    gate.preflight_all_lane_source_packets_before_pointer(
        original,
        [{"id": "qwen3_primary_adversarial_checker", "status": "enabled"}],
        12_288,
    )

    # Preflight is observational: it must not erase Grumpy's inline bytes or
    # claim that a durable pointer has already been written.
    assert original["SOURCE_ARTIFACTS"] == [artifact]
    assert original["PROVENANCE"]["source_delivery"]["transport"] == "inline_complete_bytes"
    assert "temporary_evidence_pointer" not in original["PROVENANCE"]


def test_pointer_backed_page_packet_does_not_copy_producer_full_artifacts(monkeypatch):
    source = "def example():\n    return 'reviewed page bytes'\n"
    artifact = {
        "path": "module.py",
        "content": source,
        "file_sha256_full": gate._source_content_sha256(source, "module.py"),
        "size_bytes": len(source.encode("utf-8")),
    }
    original = _packet(2)
    original["FULL_ARTIFACTS"] = [artifact]
    pointer_digest = "b" * 64
    original["PROVENANCE"].update({
        "pointer_verified": True,
        "temporary_evidence_pointer": {
            "memory_id": "memory-evidence-page-copy-test",
            "source_packet_sha256": pointer_digest,
            "packet_sha256": pointer_digest,
            "verified": True,
            "retention_verified": True,
        },
    })
    original["PROVENANCE"]["full_artifacts_transport"] = gate.full_artifacts_transport_attestation(original)
    page = gate._source_review_pages_from_artifacts([artifact])[0]

    real_copy = gate.deep_copy_json
    copied_full_artifacts = []

    def observe_copy(value):
        if isinstance(value, dict) and "FULL_ARTIFACTS" in value:
            copied_full_artifacts.append(True)
        return real_copy(value)

    monkeypatch.setattr(gate, "deep_copy_json", observe_copy)
    packets = gate.lane_packets_for_budget(
        original,
        12288,
        pointer_already_verified=True,
        source_page=page,
        lane_id="qwen3_primary_adversarial_checker",
    )

    assert copied_full_artifacts == []
    assert len(packets) == 1
    assert packets[0]["SOURCE_PAGES"] == [page]
    assert packets[0]["SOURCE_DELIVERY"]["parent_memory_id"] == "memory-evidence-page-copy-test"
