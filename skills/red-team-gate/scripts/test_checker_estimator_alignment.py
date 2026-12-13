"""The parent must never underestimate the actual child review payload."""

import copy
import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


RUNTIME = Path(__file__).resolve().parents[1] / "runtime/primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))


def load(name, filename):
    loader = SourceFileLoader(name, str(RUNTIME / "bin" / filename))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PARENT = load("estimator_alignment_parent", "primus-general-code-review")
CHILD = load("estimator_alignment_child", "primus-adversarial-code-checker")


@pytest.mark.parametrize("source", ["print(1)", "name = 'café 🐍'", "x" * 7000])
def test_lane_preflight_covers_actual_child_user_payload(source):
    original = {
        "TASK": "review",
        "ACCEPTANCE_CRITERIA": ["Source is reviewed"],
        "DIFF_OR_FILES": [{"path": "src.py", "diff": "+ " + source}],
        "TESTS": ["T1|assertion=source reviewed|covers=AC-001|status=PASS"],
        "EVIDENCE": [],
        "KNOWN_CONSTRAINTS": [],
        "OUT_OF_SCOPE": [],
        "PROVENANCE": {"repo_or_scope": "fixture", "base_revision": "a", "artifact_refs": ["src.py"],
                       "complete_packet": True, "provenance_verified": True},
    }
    packets, _, _ = PARENT.lane_packets_for_source_pages(
        original, 12288, source_pages=[], pointer_already_verified=True,
        source_samples=[], source_samples_sha256="",
        lane_id="solid_snake_hidden_path_reliability", prior_route_receipts=[],
    )
    assert len(packets) == 1
    normalized = CHILD.normalize_input(copy.deepcopy(packets[0]), Path("fixture"))
    packet_id, digest = CHILD.packet_identity(normalized)
    actual = len(CHILD.build_user_content(normalized, packet_id, digest).encode("utf-8"))
    assert PARENT.checker_user_content_chars(packets[0]) >= actual


@pytest.mark.parametrize("requested_budget", [12288, 30000])
def test_solid_snake_never_auto_expands_past_its_packet_limit(requested_budget):
    original = {
        "TASK": "review",
        "ACCEPTANCE_CRITERIA": ["Source is reviewed"],
        "DIFF_OR_FILES": [{"path": "src.py", "diff": "+ " + "x" * 14000}],
        "TESTS": ["T1|assertion=source reviewed|covers=AC-001|status=PASS"],
        "EVIDENCE": [], "KNOWN_CONSTRAINTS": [], "OUT_OF_SCOPE": [],
        "PROVENANCE": {"repo_or_scope": "fixture", "base_revision": "a", "artifact_refs": ["src.py"],
                       "complete_packet": True, "provenance_verified": True},
    }
    with pytest.raises(ValueError):
        PARENT.compatible_lane_packets_for_budget(
            original, requested_budget, pointer_already_verified=True,
            lane_id="solid_snake_hidden_path_reliability",
        )


def test_solid_snake_dispatch_budget_stays_capped_for_a_small_packet():
    original = {
        "TASK": "review", "ACCEPTANCE_CRITERIA": ["Source is reviewed"],
        "DIFF_OR_FILES": [{"path": "src.py", "diff": "+ print(1)"}],
        "TESTS": ["T1|assertion=source reviewed|covers=AC-001|status=PASS"],
        "EVIDENCE": [], "KNOWN_CONSTRAINTS": [], "OUT_OF_SCOPE": [],
        "PROVENANCE": {"repo_or_scope": "fixture", "base_revision": "a", "artifact_refs": ["src.py"],
                       "complete_packet": True, "provenance_verified": True},
    }
    packets, _, selected = PARENT.lane_packets_for_source_pages(
        original, 30000, source_pages=[], pointer_already_verified=True,
        source_samples=[], source_samples_sha256="",
        lane_id="solid_snake_hidden_path_reliability", prior_route_receipts=[],
    )
    assert len(packets) == 1 and selected == 12288
    assert PARENT.checker_user_content_chars(packets[0]) <= selected


def test_other_lanes_can_use_a_larger_validated_tier_without_losing_source():
    source = "+ " + "x" * 14000
    original = {
        "TASK": "review", "ACCEPTANCE_CRITERIA": ["Source is reviewed"],
        "DIFF_OR_FILES": [{"path": "src.py", "diff": source}],
        "TESTS": ["T1|assertion=source reviewed|covers=AC-001|status=PASS"],
        "EVIDENCE": [], "KNOWN_CONSTRAINTS": [], "OUT_OF_SCOPE": [],
        "PROVENANCE": {"repo_or_scope": "fixture", "base_revision": "a", "artifact_refs": ["src.py"],
                       "complete_packet": True, "provenance_verified": True},
    }
    packets, selected = PARENT.compatible_lane_packets_for_budget(
        original, 12288, pointer_already_verified=True, lane_id="official_pr_code_reviewer",
    )
    assert selected > 12288 and source in str(packets[0]["DIFF_OR_FILES"])


def test_verified_source_page_estimate_covers_actual_child_payload():
    fixture_path = Path(__file__).with_name("test_verified_source_page_scope_adjudicator.py")
    spec = importlib.util.spec_from_file_location("estimator_page_fixture", fixture_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    packet = module._verified_page_packet()
    normalized = CHILD.normalize_input(copy.deepcopy(packet), Path("fixture"))
    packet_id, digest = CHILD.packet_identity(normalized)
    actual = len(CHILD.build_user_content(normalized, packet_id, digest).encode("utf-8"))
    assert PARENT.checker_user_content_chars(packet) >= actual


def test_page_estimate_includes_gate_execution_evidence():
    fixture_path = Path(__file__).with_name("test_verified_source_page_scope_adjudicator.py")
    spec = importlib.util.spec_from_file_location("estimator_page_gate_evidence_fixture", fixture_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    packet = module._verified_page_packet()
    packet["GATE_EXECUTION_EVIDENCE"] = {"prior_route_receipts": [{"request_id": "receipt-🐍"}] * 20}
    normalized = CHILD.normalize_input(copy.deepcopy(packet), Path("fixture"))
    packet_id, digest = CHILD.packet_identity(normalized)
    content = CHILD.build_user_content(normalized, packet_id, digest)
    assert "prior_route_receipts" in content
    assert PARENT.checker_user_content_chars(packet) >= len(content.encode("utf-8"))
