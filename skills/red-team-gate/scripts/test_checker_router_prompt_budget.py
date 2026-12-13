"""The local reviewer must never silently accept router-managed source excerpts."""

import importlib.util
import hashlib
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys

import pytest


RUNTIME = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
loader = SourceFileLoader("prompt_budget_checker_test", str(RUNTIME / "bin" / "primus-adversarial-code-checker"))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
CHECKER = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = CHECKER
spec.loader.exec_module(CHECKER)


def policy():
    return {
        "route_mode": "local_router_fail_loud", "cloud_fallback_enabled": False,
        "token_policy": {
            "default_completion_profile": "balanced_4k",
            "completion_profiles": {
                "balanced_4k": {"max_completion_tokens": 4096, "min_completion_tokens_after_pressure": 4096, "max_prompt_tokens": 15360, "max_total_tokens": 19456},
                "expanded_8k": {"max_completion_tokens": 8192, "min_completion_tokens_after_pressure": 8192, "max_prompt_tokens": 11264, "max_total_tokens": 19456},
            },
        },
        "context_policy": {"per_slot_context_tokens": 19456, "prompt_char_token_ratio": 3, "safe_prompt_chars": 46080},
    }


def request(chars, *, expanded=False):
    value = {"messages": [{"role": "system", "content": "review"}, {"role": "user", "content": "s" * chars}], "max_tokens": 8192 if expanded else 4096}
    if expanded:
        value["inference_profile"] = "expanded_8k"
    return value


def test_complete_source_fits_only_with_sufficient_profile(monkeypatch):
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": True, "payload": policy()})
    assert CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(35000))["profile"] == "balanced_4k"
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="complete review source"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(35000, expanded=True))
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="complete review source"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(50000))


def test_missing_or_cloud_enabled_policy_fails_closed(monkeypatch):
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": False})
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="unavailable"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(10))
    root = policy()
    root["cloud_fallback_enabled"] = True
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": True, "payload": root})
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="local-only"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(10))


def test_invalid_advertised_limit_fails_closed(monkeypatch):
    root = policy()
    root["context_policy"]["prompt_char_token_ratio"] = True
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": True, "payload": root})
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="invalid limits"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(10))


def test_multibyte_source_cannot_bypass_prompt_budget(monkeypatch):
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": True, "payload": policy()})
    payload = request(1)
    payload["messages"][1]["content"] = "😀" * 12000
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="complete review source"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, payload)


def test_hash_dense_receipts_do_not_pass_on_character_ratio_alone(monkeypatch):
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": True, "payload": policy()})
    payload = request(1)
    hashes = " ".join(hashlib.sha256(str(index).encode()).hexdigest() for index in range(330))
    payload["messages"][1]["content"] = hashes + (" ordinary prose" * 1500)
    assert len(payload["messages"][1]["content"]) // 3 < 15360
    with pytest.raises(CHECKER.LocalPromptCapacityError, match="complete review source"):
        CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, payload)


def test_prompt_budget_does_not_claim_an_exact_token_count(monkeypatch):
    monkeypatch.setattr(CHECKER, "_probe_local_json", lambda _url: {"ok": True, "payload": policy()})
    result = CHECKER.validate_current_router_prompt_budget(CHECKER.DEFAULT_ROUTER_BASE, request(1000))
    assert result["exact_token_count_verified"] is False


def test_local_policy_probe_disables_environment_proxies(monkeypatch):
    handlers = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return b"{}"

    class Opener:
        def open(self, *_args, **_kwargs):
            return Response()

    def build(*items):
        handlers.extend(items)
        return Opener()

    monkeypatch.setattr(CHECKER.urllib.request, "build_opener", build)
    assert CHECKER._probe_local_json("http://127.0.0.1:11888/")["ok"]
    proxy = next(item for item in handlers if isinstance(item, CHECKER.urllib.request.ProxyHandler))
    assert proxy.proxies == {}
    assert any(isinstance(item, CHECKER.RejectInferenceRedirects) for item in handlers)
