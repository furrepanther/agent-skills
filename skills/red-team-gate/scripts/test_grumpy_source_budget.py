"""Grumpy must receive complete source, even when its evidence budget is tight."""

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
loader = SourceFileLoader("grumpy_source_budget_test", str(ROOT / "bin" / "primus-general-code-review"))
spec = importlib.util.spec_from_loader(loader.name, loader)
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)


def packet(source):
    return {
        "TASK": "Review all source bytes.",
        "ACCEPTANCE_CRITERIA": ["All source is visible."],
        "DIFF_OR_FILES": source,
        "TESTS": ["T1|assertion=source is visible|covers=AC-001|status=PASS"],
        "EVIDENCE": [{"id": "ev1", "status": "pass"}],
        "KNOWN_CONSTRAINTS": ["No source truncation."],
        "OUT_OF_SCOPE": ["Deployment."],
        "PROVENANCE": {"repo_or_scope": "fixture"},
    }


def test_grumpy_builder_rejects_index_without_complete_inline_source():
    source = [{"path": "code.py", "diff": "BEGIN_SOURCE\n" + "x" * 6000 + "\nEND_SOURCE"}]
    with pytest.raises(ValueError, match="Grumpy.*source"):
        gate.build_grumpy_packet(packet(source), [], 1800, 12000, 1200)


def test_sdlc_lane_rejects_index_without_complete_inline_source():
    source = [{"path": "code.py", "diff": "BEGIN_SOURCE\n" + "x" * 6000 + "\nEND_SOURCE"}]
    with pytest.raises(ValueError, match="single lane packet preflight failed"):
        gate.compact_single_lane_packet(packet(source), 3000)


def test_sdlc_lane_keeps_complete_inline_source_when_it_fits():
    source = [{"path": "code.py", "diff": "BEGIN_SOURCE\n" + "x" * 6000 + "\nEND_SOURCE"}]
    result = gate.compact_single_lane_packet(packet(source), 12000)
    assert source[0]["diff"] in result["DIFF_OR_FILES"]


@pytest.mark.parametrize("source", [
    ["code.py"],
    "complete_evidence_index=yes; mode=entry_list; entries=1; all_items_listed=yes; "
    "prefix_table=x:\n[1/1] path=x:code.py entry_sha256_full=" + "a" * 64
    + " entry_sha256_full_len=64 chars=6000",
])
def test_grumpy_rejects_path_or_digest_only_evidence(source):
    with pytest.raises(ValueError, match="Grumpy.*source"):
        gate.build_grumpy_packet(packet(source), [], 12000, 12000, 1200)


def test_separate_source_artifacts_must_cover_the_exact_requested_paths():
    assert gate.source_artifacts_cover_diff({"SOURCE_ARTIFACTS": [{"path": "code.py"}]}, ["code.py"])
    assert not gate.source_artifacts_cover_diff({"SOURCE_ARTIFACTS": [{"path": "other.py"}]}, ["code.py"])


def test_grumpy_budget_never_replaces_complete_source_with_digest_index():
    source = [{"path": "code.py", "diff": "BEGIN_SOURCE\n" + "x" * 6000 + "\nEND_SOURCE"}]
    built = gate.build_grumpy_packet(packet(source), [], 12000, 12000, 1200)
    with pytest.raises(ValueError, match="Grumpy review packet preflight failed"):
        gate.fit_grumpy_packet_to_budget(built, 3000)


def test_grumpy_budget_preserves_source_when_optional_lane_metadata_can_shrink():
    source = [{"path": "code.py", "diff": "BEGIN_SOURCE\n" + "x" * 4500 + "\nEND_SOURCE"}]
    built = gate.build_grumpy_packet(packet(source), [], 12000, 12000, 1200)
    built["SDLC_REVIEW_EVIDENCE"]["optional_verbose"] = "y" * 10000
    fitted = gate.fit_grumpy_packet_to_budget(built, 11000)
    assert source[0]["diff"] in fitted["DIFF_OR_FILES"]
    assert gate.checker_user_content_chars(fitted) <= 11000
