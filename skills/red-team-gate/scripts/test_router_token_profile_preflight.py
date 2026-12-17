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


def router_documents(*, cloud: bool = False, max_completion: int = 8192,
                     min_after_pressure: int = 8192, max_prompt: int = 11264,
                     max_total: int = 19456, per_slot: int = 19456,
                     safe_prompt_chars: int = 196608,
                     alias: str = "local-inference-11888") -> tuple[dict, dict]:
    root = {
        "route_mode": "local_router_fail_loud",
        "worker_model": alias,
        "physical_worker_model": "qwen4-35b-a3b-1m",
        "cloud_fallback_enabled": cloud,
        "token_policy": {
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
            "safe_prompt_chars": safe_prompt_chars,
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


def main() -> int:
    root, models = router_documents()
    result = run_with(root, models, [8192, 4096, 768])
    assert result["physical_worker_model"] == "qwen4-35b-a3b-1m"
    assert result["cloud_fallback_enabled"] is False
    assert result["safe_prompt_chars"] == 196608
    assert result["validated_lane_content_chars"] + result["lane_system_prompt_headroom_chars"] <= 196608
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

    root, models = router_documents(safe_prompt_chars=170000)
    try:
        run_with(root, models, [8192])
    except ValueError as exc:
        assert "safe prompt character capacity" in str(exc)
    else:
        raise AssertionError("router profile below the page-review ceiling was accepted")

    with mock.patch.dict(REVIEW.os.environ, {"PRIMUS_INFERENCE_ROUTER_V1_URL": "http://192.168.0.86:11888/v1"}):
        with mock.patch.object(REVIEW.urllib.request, "build_opener") as build_opener:
            try:
                REVIEW.validate_local_router_token_capacity([8192])
            except ValueError as exc:
                assert "canonical Primus router" in str(exc)
            else:
                raise AssertionError("non-loopback router override was accepted")
            build_opener.assert_not_called()

    print("router-token-profile-preflight: PASS (capacity, cloud, context, and endpoint guards)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
