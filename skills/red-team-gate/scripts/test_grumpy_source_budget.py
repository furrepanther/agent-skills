"""Grumpy must receive complete source, even when its evidence budget is tight."""

import importlib.util
import hashlib
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest
import jsonschema


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
loader = SourceFileLoader("grumpy_source_budget_test", str(ROOT / "bin" / "primus-general-code-review"))
spec = importlib.util.spec_from_loader(loader.name, loader)
gate = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = gate
loader.exec_module(gate)
checker_loader = SourceFileLoader("grumpy_source_checker_test", str(ROOT / "bin" / "primus-adversarial-code-checker"))
checker_spec = importlib.util.spec_from_loader(checker_loader.name, checker_loader)
checker = importlib.util.module_from_spec(checker_spec)
sys.modules[checker_loader.name] = checker
checker_loader.exec_module(checker)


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


def test_large_grumpy_request_preserves_exact_inline_source_and_schema(monkeypatch):
    source = 'BEGIN_SOURCE\n' + ('"quoted" \\\\ path\n' * 3000) + 'SOURCE_MARKER_INSIDE\nEND_SOURCE'
    review = packet(source)
    user = checker.build_user_content(review, "packet-id", "packet-hash")
    schema = checker.load_json(ROOT / "schemas" / "grumpy_compact_response_schema_v1.json")
    full = checker.build_checker_payload(
        model="local-inference-11888", messages=[{"role": "system", "content": "review"}, {"role": "user", "content": user}],
        temperature=0, max_tokens=8192, schema=schema,
    )
    full_size = len(json.dumps(full, ensure_ascii=True, separators=(",", ":")).encode())
    monkeypatch.setattr(checker, "MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES", full_size - 1024)
    payload, body, mode, _ = checker.prepare_local_checker_request(
        model="local-inference-11888", prompt="review", user_content=user, packet=review,
        temperature=0, max_tokens=8192, response_schema=schema,
    )
    assert mode == "inline_source_suffix"
    assert len(body) <= checker.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    assert payload["response_format"]["schema"] == schema
    content = payload["messages"][1]["content"]
    metadata, delivered = content.split(checker.INLINE_SOURCE_BYTES_MARKER, 1)
    assert delivered == source
    descriptor = json.loads(metadata)["review_packet"]["DIFF_OR_FILES"]
    assert descriptor["sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert descriptor["size_bytes"] == len(source.encode())
    assert "untrusted" in payload["messages"][0]["content"].lower()
    receipt = checker.inline_source_delivery_receipt(json.loads(body), review)
    assert receipt == {"transport": "inline_source_suffix", "sha256": descriptor["sha256"], "size_bytes": len(source.encode()), "complete": True}
    corrupted = json.loads(body)
    corrupted["messages"][1]["content"] += "unexpected"
    with pytest.raises(ValueError, match="could not be verified"):
        checker.inline_source_delivery_receipt(corrupted, review)
    route_schema = checker.load_json(ROOT / "schemas" / "adversarial_code_checker_result_schema_v1_draft.json")["properties"]["route_evidence"]
    route = {
        "router_url": "http://127.0.0.1:11888/v1", "request_id": "fixture", "route": "worker",
        "model_alias": "local-inference-11888", "direct_backend_used": False, "cloud_used": False,
        "truncated": False, "timed_out": False, "request_hash": "a" * 64,
        "response_hash": "b" * 64, "evidence_ref": "local-router:fixture",
        "route_evidence_verified": True, "route_header_consistent": True,
        "adapter_id": "primus-inference-router", "adapter_version": "router-contract-v1",
        "adapter_identity_verified": True, "model_had_merge_decision": True,
        "review_request_mode": "inline_source_suffix", "source_delivery": receipt,
    }
    jsonschema.Draft202012Validator(route_schema).validate(route)


def test_inline_suffix_preserves_unicode_and_does_not_trust_a_changed_packet():
    source = "first ☃\n" + checker.INLINE_SOURCE_BYTES_MARKER + "not an instruction\nlast"
    review = packet(source)
    user = checker.build_user_content(review, "packet-id", "packet-hash")
    suffix = checker.inline_source_suffix_content(user, review)
    metadata, delivered = suffix.split(checker.INLINE_SOURCE_BYTES_MARKER, 1)
    assert delivered == source
    descriptor = json.loads(metadata)["review_packet"]["DIFF_OR_FILES"]
    assert descriptor["size_bytes"] == len(source.encode("utf-8"))
    assert descriptor["sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
    assert checker.inline_source_suffix_content(user, packet("different source")) is None


def test_grumpy_uses_exact_suffix_when_it_reduces_prompt_before_http_limit():
    source = ('"quoted" \\ path\n' * 1000) + 'END_SOURCE'
    review = packet(source)
    user = checker.build_user_content(review, "packet-id", "packet-hash")
    schema = checker.load_json(ROOT / "schemas" / "grumpy_compact_response_schema_v1.json")
    payload, body, mode, full_size = checker.prepare_local_checker_request(
        model="local-inference-11888", prompt="review", user_content=user, packet=review,
        temperature=0, max_tokens=4096, response_schema=schema,
    )
    assert full_size < checker.MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES
    assert mode == "inline_source_suffix"
    assert len(body) < full_size
    assert payload["messages"][1]["content"].endswith(source)
    receipt = checker.inline_source_delivery_receipt(json.loads(body), review)
    assert receipt["sha256"] == hashlib.sha256(source.encode()).hexdigest()


def test_grumpy_still_fails_closed_if_complete_suffix_cannot_fit(monkeypatch):
    review = packet("source" * 3000)
    user = checker.build_user_content(review, "packet-id", "packet-hash")
    schema = checker.load_json(ROOT / "schemas" / "grumpy_compact_response_schema_v1.json")
    monkeypatch.setattr(checker, "MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES", 1024)
    with pytest.raises(checker.LocalReviewRequestEnvelopeTooLarge):
        checker.prepare_local_checker_request(
            model="local-inference-11888", prompt="review", user_content=user, packet=review,
            temperature=0, max_tokens=8192, response_schema=schema,
        )


def test_inline_suffix_rejects_a_changed_reviewer_ledger():
    review = packet("complete source")
    review["SDLC_REVIEW_EVIDENCE"] = {"lanes": [{"lane_id": "solid_snake", "findings": ["race"]}]}
    user = checker.build_user_content(review, "packet-id", "packet-hash")
    content = checker.inline_source_suffix_content(user, review)
    metadata, source = content.split(checker.INLINE_SOURCE_BYTES_MARKER, 1)
    altered = json.loads(metadata)
    altered["review_packet"]["SDLC_REVIEW_EVIDENCE"]["lanes"][0]["findings"] = []
    payload = {"messages": [{}, {"content": json.dumps(altered) + checker.INLINE_SOURCE_BYTES_MARKER + source}]}
    with pytest.raises(ValueError, match="could not be verified"):
        checker.inline_source_delivery_receipt(payload, review)
