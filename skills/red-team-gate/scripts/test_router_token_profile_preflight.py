#!/usr/bin/env python3
"""Fail-closed tests for local router token-profile preflight."""
from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import json
import sys
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME = SKILL_ROOT / "runtime" / "primus-local-v1"
BIN = RUNTIME / "bin"
sys.path[:0] = [str(BIN), str(RUNTIME / "lib")]

loader = SourceFileLoader("primus_general_code_review_preflight_test", str(BIN / "primus-general-code-review"))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
REVIEW = importlib.util.module_from_spec(spec)
loader.exec_module(REVIEW)

checker_loader = SourceFileLoader("primus_adversarial_checker_capacity_test", str(BIN / "primus-adversarial-code-checker"))
checker_spec = importlib.util.spec_from_loader(checker_loader.name, checker_loader)
assert checker_spec is not None
CHECKER = importlib.util.module_from_spec(checker_spec)
checker_loader.exec_module(CHECKER)


def router_documents(*, cloud: bool = False, max_completion: int = 8192,
                     min_after_pressure: int = 8192, max_prompt: int = 11264,
                     max_total: int = 19456, per_slot: int = 19456,
                     alias: str = "local-inference-11888") -> tuple[dict, dict]:
    root = {
        "route_mode": "local_router_fail_loud",
        "worker_model": alias,
        "physical_worker_model": "qwen4-35b-a3b-1m",
        "cloud_fallback_enabled": cloud,
        "token_policy": {
            "default_completion_profile": "balanced_4k",
            "completion_profiles": {
                "balanced_4k": {
                    "max_completion_tokens": 4096,
                    "min_completion_tokens_after_pressure": 4096,
                    "max_prompt_tokens": 15360,
                    "max_total_tokens": 19456,
                },
                "expanded_8k": {
                    "max_completion_tokens": max_completion,
                    "min_completion_tokens_after_pressure": min_after_pressure,
                    "max_prompt_tokens": max_prompt,
                    "max_total_tokens": max_total,
                },
            }
        },
        "context_policy": {
            "per_slot_context_tokens": per_slot,
            "prompt_char_token_ratio": 3,
            "safe_prompt_chars": 46080,
        },
    }
    models = {"data": [{"id": alias}, {"id": "qwen4-35b-a3b-1m"}]}
    return root, models


class FakeResponse:
    def __init__(self, value: dict):
        self.body = json.dumps(value).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def getcode(self):
        return 200

    def read(self, _limit):
        return self.body


class FakeOpener:
    def __init__(self, responses: list[dict]):
        self.responses = list(responses)
        self.urls: list[str] = []

    def open(self, request, timeout):
        assert timeout == 5.0
        self.urls.append(request.full_url)
        return FakeResponse(self.responses.pop(0))


def run_with(root: dict, models: dict, budgets: list[int]):
    opener = FakeOpener([root, models])
    with mock.patch.object(REVIEW.urllib.request, "build_opener", return_value=opener):
        with mock.patch.dict(REVIEW.os.environ, {"PRIMUS_INFERENCE_ROUTER_V1_URL": REVIEW.LOCAL_ROUTER_BASE_URL}):
            result = REVIEW.validate_local_router_token_capacity(budgets)
    assert opener.urls == ["http://127.0.0.1:11888/", "http://127.0.0.1:11888/v1/models"]
    return result


def source_page_packets() -> tuple[list[dict], dict]:
    changed_paths = [f"mcp_agent_mail/src/module_{index:02}.py" for index in range(87)]
    supporting_path = "agent_skills/skills/red-team-gate/scripts/test_router_token_profile_preflight.py"
    long_source = ("# reviewed source bytes with ordinary code-text token density\n" * 400)[:18_000]
    artifacts = []
    for index, path in enumerate(changed_paths):
        content = long_source if index == 0 else f"def module_{index}():\n    return {index}\n"
        artifacts.append({
            "path": path,
            "content": content,
            "file_sha256_full": REVIEW._source_content_sha256(content, path),
            "size_bytes": len(content.encode("utf-8")),
        })
    support_content = "unchanged token-profile test support\n"
    artifacts.append({
        "path": supporting_path,
        "content": support_content,
        "file_sha256_full": REVIEW._source_content_sha256(support_content, supporting_path),
        "size_bytes": len(support_content.encode("utf-8")),
    })
    artifacts.sort(key=lambda item: item["path"])
    source_packet_sha256 = "b" * 64
    packet = {
        "TASK": "Review the complete source candidate against its acceptance criteria.",
        "ACCEPTANCE_CRITERIA": [{
            "id": "AC-001",
            "text": "Every changed file is fully reviewed from digest-verified source pages; supporting source is labeled separately.",
        }],
        "DIFF_OR_FILES": [{"path": path, "diff": f"diff --git a/{path} b/{path}"} for path in changed_paths],
        "TESTS": ["T1|assertion=all verified source pages reach the reviewer|covers=AC-001|status=PASS"],
        "EVIDENCE": [{
            "id": "ev-1", "criterion_id": "AC-001", "test_or_locus": "source-page token-profile regression",
            "input_boundary": "87 changed paths, one supporting path, and an 18 KB page",
            "observed_outcome": "the exact child prompt fits balanced_4k and fails expanded_8k",
            "status": "pass", "artifact_ref": "inline:test_router_token_profile_preflight.py",
        }],
        "KNOWN_CONSTRAINTS": ["Local router only; no cloud fallback."],
        "OUT_OF_SCOPE": ["Production changes."],
        "PROVENANCE": {
            "repo_or_scope": "source-page token-profile regression",
            "base_revision": "a" * 40,
            "source_identity": "deterministic test fixture",
            "observed_at_utc": "2026-12-14T00:00:00Z",
            "artifact_refs": [item["path"] for item in artifacts],
            "provenance_verified": True,
            "complete_packet": True,
            "pointer_verified": True,
            "temporary_evidence_pointer": {
                "memory_id": "test-only-evidence-pointer",
                "source_packet_sha256": source_packet_sha256,
                "packet_sha256": source_packet_sha256,
                "verified": True,
                "retention_verified": True,
            },
            "supporting_artifact_refs": [supporting_path],
        },
        "FULL_ARTIFACTS": artifacts,
    }
    packet["PROVENANCE"]["full_artifacts_transport"] = REVIEW.full_artifacts_transport_attestation(packet)
    pages = REVIEW._source_review_pages_from_artifacts(artifacts, page_bytes=18_000)
    packets, packet_pages, _ = REVIEW.lane_packets_for_source_pages(
        packet,
        REVIEW.MAX_SAFE_LANE_REVIEW_CHARS,
        source_pages=pages,
        pointer_already_verified=True,
        source_samples=None,
        source_samples_sha256="",
        lane_id="qwen3_primary_adversarial_checker",
    )
    assert len(packets) == len(pages) == len(packet_pages)
    long_packet = next(
        item for item in packets
        if item["SOURCE_PAGES"][0]["path"] == changed_paths[0]
    )
    support_packet = next(
        item for item in packets
        if item["SOURCE_PAGES"][0]["path"] == supporting_path
    )
    assert long_packet["SOURCE_PAGES"][0]["size_bytes"] == 18_000
    assert long_packet["SOURCE_DELIVERY"]["source_file_role"] == "changed"
    assert support_packet["SOURCE_DELIVERY"]["source_file_role"] == "supporting"
    assert all(not item.get("SOURCE_FILE_SAMPLES") for item in packets)
    return packets, long_packet


def test_exact_child_source_pages_fit_only_the_balanced_profile():
    root, _ = router_documents()
    root["token_policy"]["default_completion_profile"] = "balanced_4k"
    prompt_path = RUNTIME / "prompts" / "adversarial_code_checker_prompt_v2_draft.md"
    schema_path = RUNTIME / "schemas" / "adversarial_code_checker_result_schema_v1_draft.json"
    prompt = CHECKER.SOURCE_PAGE_SLICE_REVIEW_CONTRACT + "\n\n" + CHECKER.runtime_prompt_from_doc(
        prompt_path.read_text(encoding="utf-8")
    )
    schema = CHECKER.load_json(schema_path)
    saved_probe = CHECKER._probe_local_json
    CHECKER._probe_local_json = lambda _url: {"ok": True, "payload": root}
    accepted = 0
    worst_estimate = 0
    try:
        packets, longest = source_page_packets()
        for packet in packets:
            packet_id, packet_hash = CHECKER.packet_identity(packet)
            user_content = CHECKER.build_user_content(packet, packet_id, packet_hash)
            payload, _body, mode, _full_size = CHECKER.prepare_local_checker_request(
                model="local-inference-11888",
                prompt=prompt,
                user_content=user_content,
                packet=packet,
                temperature=0.0,
                max_tokens=4096,
                response_schema=schema,
            )
            CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, payload)
            assert mode == "full" and payload["max_tokens"] == 4096
            assert "inference_profile" not in payload
            accepted += 1

        packet_id, packet_hash = CHECKER.packet_identity(longest)
        user_content = CHECKER.build_user_content(longest, packet_id, packet_hash)
        expanded = CHECKER.build_checker_payload(
            model="local-inference-11888",
            messages=[{"role": "system", "content": prompt}, {"role": "user", "content": user_content}],
            temperature=0.0,
            max_tokens=8192,
            schema=schema,
        )
        try:
            CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, expanded)
        except CHECKER.LocalPromptCapacityError as exc:
            assert "expanded_8k" in str(exc)
        else:
            raise AssertionError("18 KB source page unexpectedly passed the 8K completion profile")
    finally:
        CHECKER._probe_local_json = saved_probe
    assert accepted == 88


def main() -> int:
    root, models = router_documents()
    result = run_with(root, models, [8192, 4096, 768])
    assert result["physical_worker_model"] == "qwen4-35b-a3b-1m"
    assert result["cloud_fallback_enabled"] is False
    assert len(result["router_capabilities_sha256"]) == 64
    assert len(result["model_catalog_sha256"]) == 64

    root, models = router_documents()
    try:
        run_with(root, models, [12000])
    except ValueError as exc:
        assert "cannot guarantee 12000" in str(exc)
    else:
        raise AssertionError("unsupported 12K completion budget was accepted")

    root, models = router_documents(cloud=True)
    try:
        run_with(root, models, [8192])
    except ValueError as exc:
        assert "cloud fallback enabled" in str(exc)
    else:
        raise AssertionError("cloud-enabled router was accepted")

    root, models = router_documents(max_prompt=12000)
    try:
        run_with(root, models, [8192])
    except ValueError as exc:
        assert "prompt/total/per-slot context" in str(exc)
    else:
        raise AssertionError("overcommitted context profile was accepted")

    with mock.patch.dict(REVIEW.os.environ, {"PRIMUS_INFERENCE_ROUTER_V1_URL": "http://192.168.0.86:11888/v1"}):
        with mock.patch.object(REVIEW.urllib.request, "build_opener") as build_opener:
            try:
                REVIEW.validate_local_router_token_capacity([8192])
            except ValueError as exc:
                assert "canonical Primus router" in str(exc)
            else:
                raise AssertionError("non-loopback router override was accepted")
            build_opener.assert_not_called()

    test_exact_child_source_pages_fit_only_the_balanced_profile()

    print("router-token-profile-preflight: PASS (capacity, source-page density, cloud, context, and endpoint guards)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
