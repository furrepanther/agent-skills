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


def test_valid_ordered_manifest_includes_unicode_multipage_and_empty_file():
    artifacts = [_artifact("first.py", "α source\n" * 90), _artifact("empty.py", "")]
    pages = gate._source_review_pages_from_artifacts(artifacts, page_bytes=256)
    coverage = gate.validate_source_review_page_sequence(pages, expected_artifacts=artifacts)
    assert len(coverage) > 2
    assert coverage[-1]["path"] == "empty.py" and coverage[-1]["size_bytes"] == 0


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
