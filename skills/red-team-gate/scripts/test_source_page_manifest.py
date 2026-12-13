"""The complete page sequence must match the verified artifact manifest."""

import copy
import hashlib
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
loader = importlib.machinery.SourceFileLoader("page_manifest_gate", str(ROOT / "bin" / "primus-general-code-review"))
spec = importlib.util.spec_from_loader(loader.name, loader)
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)
checker_loader = importlib.machinery.SourceFileLoader("page_manifest_checker", str(ROOT / "bin" / "primus-adversarial-code-checker"))
checker_spec = importlib.util.spec_from_loader(checker_loader.name, checker_loader)
checker = importlib.util.module_from_spec(checker_spec)
sys.modules[checker_loader.name] = checker
checker_loader.exec_module(checker)
sys.path.insert(0, str(Path(__file__).parent))
from review_packet_builder import PacketError, build_packet, sample_draft


def _artifact(path, content):
    return {"path": path, "content": content,
            "file_sha256_full": hashlib.sha256(content.encode("utf-8")).hexdigest()}


def _renumber(pages):
    pages = copy.deepcopy(pages)
    for index, page in enumerate(pages):
        page["page_index"] = index
        page["page_count"] = len(pages)
    return pages


def test_page_coverage_rejects_omitted_entire_file_even_after_renumbering():
    artifacts = [_artifact("first.py", "first"), _artifact("second.py", "second")]
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    reduced = _renumber(pages[:1])
    # This remains internally consistent, so the manifest must be checked too.
    assert gate.validate_source_review_page_sequence(reduced)
    with pytest.raises(ValueError, match="manifest"):
        gate.validate_source_review_page_sequence(reduced, expected_artifacts=artifacts)


def test_page_coverage_rejects_reordered_complete_files():
    artifacts = [_artifact("first.py", "first"), _artifact("second.py", "second")]
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    reversed_pages = _renumber(list(reversed(pages)))
    assert gate.validate_source_review_page_sequence(reversed_pages)
    with pytest.raises(ValueError, match="manifest"):
        gate.validate_source_review_page_sequence(reversed_pages, expected_artifacts=artifacts)


def test_interleaved_pages_for_one_file_are_rejected():
    artifacts = [_artifact("first.py", "a" * 400), _artifact("second.py", "b")]
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    assert len(pages) == 3
    interleaved = _renumber([pages[0], pages[2], pages[1]])
    with pytest.raises(ValueError, match="not contiguous"):
        gate.validate_source_review_page_sequence(interleaved, expected_artifacts=artifacts)


@pytest.mark.parametrize("field,bad_value", [
    ("page_index", 0.0), ("page_count", 2.0), ("complete_file", "false"),
    ("complete_file", None), ("complete_file", 0),
])
def test_page_sequence_rejects_untyped_metadata(field, bad_value):
    artifact = _artifact("multi.py", "a" * 400)
    pages = gate._source_review_pages_from_artifacts([artifact], page_bytes=256)
    pages[0][field] = bad_value
    with pytest.raises(ValueError):
        gate.validate_source_review_page_sequence(pages, expected_artifacts=[artifact])


def test_nonempty_file_cannot_include_a_zero_length_page():
    artifact = _artifact("multi.py", "a" * 400)
    pages = gate._source_review_pages_from_artifacts([artifact], page_bytes=256)
    empty = copy.deepcopy(pages[0])
    empty.update({"content": "", "size_bytes": 0, "byte_start": 0, "byte_end": 0,
                  "page_sha256_full": hashlib.sha256(b"").hexdigest(), "complete_file": False})
    pages = _renumber([empty, *pages])
    with pytest.raises(ValueError):
        gate.validate_source_review_page_sequence(pages, expected_artifacts=[artifact])


def test_valid_ordered_manifest_includes_unicode_multipage_and_empty_file():
    artifacts = [_artifact("first.py", "α 中文 🐍 e\u0301 source\n" * 90), _artifact("empty.py", "")]
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    coverage = gate.validate_source_review_page_sequence(pages, expected_artifacts=artifacts)
    assert len(coverage) > 2
    assert coverage[-1]["path"] == "empty.py" and coverage[-1]["size_bytes"] == 0
    assert b"".join(page["content"].encode("utf-8") for page in pages if page["path"] == "first.py") == artifacts[0]["content"].encode("utf-8")


def test_missing_optional_size_is_derived_from_utf8_bytes():
    artifact = _artifact("unicode.py", "α🐍")
    projected, _ = gate._canonical_source_artifacts([artifact])
    assert projected[0]["size_bytes"] == len("α🐍".encode("utf-8"))
    pages = gate._source_review_pages_from_artifacts([artifact], page_bytes=256)
    assert gate.validate_source_review_page_sequence(pages, expected_artifacts=[artifact])


@pytest.mark.parametrize("declared_size", [0, True, 1.0, "1"])
def test_incorrect_or_untyped_declared_sizes_are_rejected_at_both_boundaries(declared_size):
    artifact = _artifact("skill.md", "a")
    artifact["size_bytes"] = declared_size
    with pytest.raises(ValueError, match="size"):
        gate.full_artifacts_transport_attestation({"FULL_ARTIFACTS": [artifact]})
    draft = sample_draft()
    draft["DIFF_OR_FILES"] = ["skill.md"]
    draft["FULL_ARTIFACTS"] = [artifact]
    draft["PROVENANCE"]["artifact_refs"] = ["skill.md"]
    with pytest.raises(PacketError, match="size"):
        build_packet(draft, wire_limit=1000, storage_limit=12000)


@pytest.mark.parametrize("declared_size", [0, True, 1.0, "1"])
def test_child_checker_independently_rejects_bad_declared_size(declared_size):
    artifact = _artifact("skill.md", "a")
    projected, delivery = gate._source_artifacts_from_full_artifacts({"FULL_ARTIFACTS": [artifact]})
    assert projected and delivery
    projected[0]["size_bytes"] = declared_size
    defects = checker._source_artifact_delivery_defects({
        "SOURCE_ARTIFACTS": projected, "PROVENANCE": {"source_delivery": delivery}})
    assert any("size" in defect for defect in defects)


@pytest.mark.parametrize("content", ["", "duplicate source"])
def test_duplicate_paths_are_rejected_in_pointer_attestation_and_page_generation(content):
    artifact = _artifact("duplicate.py", content)
    with pytest.raises(ValueError, match="unique path"):
        gate.full_artifacts_transport_attestation({"FULL_ARTIFACTS": [artifact, copy.deepcopy(artifact)]})
    with pytest.raises(ValueError, match="unique path"):
        gate._source_review_pages_from_artifacts([artifact, copy.deepcopy(artifact)], page_bytes=256)


def test_hydration_rejects_a_page_generator_that_loses_a_whole_file(monkeypatch):
    artifacts = [_artifact("first.py", "first"), _artifact("second.py", "second")]
    content = json.dumps({"FULL_ARTIFACTS": artifacts}, sort_keys=True)
    pointer = {"memory_id": "test-pointer", "content_sha256": gate._text_sha256(content)}
    monkeypatch.setattr(gate, "_verified_temporary_evidence_pointer_record",
                        lambda pointer: ({}, {}, "a" * 64))
    monkeypatch.setattr(gate, "_memory_record_content", lambda *args, **kwargs: content)
    original = gate._source_review_pages_from_artifacts
    monkeypatch.setattr(gate, "_source_review_pages_from_artifacts",
                        lambda artifacts: original(artifacts[:1], page_bytes=256))
    with pytest.raises(ValueError, match="manifest"):
        gate._hydrate_source_review_pages(pointer)
