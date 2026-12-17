"""Regression coverage for local-router liveness telemetry field contracts."""

from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
from pathlib import Path
import sys
import time
import urllib.error


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-adversarial-code-checker"
loader = SourceFileLoader("router_progress_checker_test", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
CHECKER = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = CHECKER
spec.loader.exec_module(CHECKER)


def test_router_prometheus_namespaces_are_normalized():
    body = b"""# TYPE llamacpp:prompt_tokens_total counter
llamacpp:prompt_tokens_total 100
llamacpp:tokens_predicted_total 9
llamacpp:requests_processing 1
inference_router_active_global 1
"""

    assert CHECKER._parse_local_metrics_body(body) == {
        "prompt_tokens_total": 100.0,
        "tokens_predicted_total": 9.0,
        "requests_processing": 1.0,
    }


def test_progress_collection_uses_router_metrics_and_real_slot_fields(monkeypatch):
    metric_urls = []

    def fake_json(url: str):
        if url.endswith("/health"):
            return {"ok": True, "status": 200, "payload": {"status": "ok"}}
        if "/queue?" in url:
            return {
                "ok": True,
                "status": 200,
                "payload": {
                    "limits": {"resident_slots": 4, "user_max_in_flight": 4},
                    "state": {
                        "active_global": 1,
                        "active_user": 1,
                        "tracked_active_leases": 1,
                        "total_admitted": 5,
                    },
                    "worker_slots": {"busy": 1, "total": 4},
                    "lease_diagnostics": {
                        "active_count": 1,
                        "leases": [
                            {
                                "released": False,
                                "owner_task_done": False,
                                "worker_task_alive": True,
                            }
                        ],
                    },
                },
            }
        if url.endswith("/slots"):
            return {
                "ok": True,
                "status": 200,
                "payload": [{"id": 2, "is_processing": True, "n_ctx": 19456, "n_prompt_tokens": 317}],
            }
        raise AssertionError(f"unexpected telemetry endpoint: {url}")

    def fake_metrics(url: str):
        metric_urls.append(url)
        return {"ok": True, "status": 200, "values": {"prompt_tokens_total": 100.0}}

    monkeypatch.setattr(CHECKER, "_probe_local_json", fake_json)
    monkeypatch.setattr(CHECKER, "_probe_local_metrics", fake_metrics)

    evidence = CHECKER.collect_review_evidence("http://127.0.0.1:11888/v1")

    assert metric_urls == ["http://127.0.0.1:11888/metrics"]
    assert evidence["metrics_ok"] is True
    assert evidence["lease_diagnostics_ok"] is True
    assert evidence["lease_active_count"] == evidence["tracked_active_leases"] == 1
    assert evidence["lease_worker_tasks_live"] == 1
    assert evidence["lease_orphaned_count"] == 0
    assert evidence["slot_progress"] == [
        {"id": 2, "id_task": 0, "is_processing": True, "n_prompt_tokens_processed": 317, "n_decoded": 0}
    ]


def _full_idle_capacity_evidence() -> dict:
    return {
        "queue_ok": True,
        "resident_slots": 4,
        "active_global": 4,
        "queued_global": 1,
        "worker_total": 4,
        "worker_busy": 0,
        "slot_total": 4,
        "slot_busy": 0,
        "lease_diagnostics_ok": True,
        "lease_active_count": 4,
        "tracked_active_leases": 4,
    }


def test_admitted_live_worker_requests_are_not_misclassified_as_broken_capacity():
    evidence = _full_idle_capacity_evidence() | {
        "lease_worker_tasks_live": 4,
        "lease_orphaned_count": 0,
    }

    assert CHECKER._capacity_ledger_is_inconsistent(evidence) is False


def test_capacity_mismatch_requires_explicitly_abandoned_leases():
    evidence = _full_idle_capacity_evidence() | {
        "lease_worker_tasks_live": 0,
        "lease_orphaned_count": 4,
    }

    assert CHECKER._capacity_ledger_is_inconsistent(evidence) is True


def test_missing_lease_diagnostics_never_prove_capacity_corruption():
    evidence = _full_idle_capacity_evidence() | {
        "lease_diagnostics_ok": False,
        "lease_worker_tasks_live": 0,
        "lease_orphaned_count": 0,
    }

    assert CHECKER._capacity_ledger_is_inconsistent(evidence) is False


def test_newly_processing_slot_counts_as_progress_without_task_id():
    before = {
        "slot_progress": [
            {"id": 2, "id_task": 0, "is_processing": False, "n_prompt_tokens_processed": 317, "n_decoded": 0}
        ]
    }
    current = {
        "slot_progress": [
            {"id": 2, "id_task": 0, "is_processing": True, "n_prompt_tokens_processed": 317, "n_decoded": 0}
        ]
    }

    assert CHECKER._evidence_slots_advanced(before, current) is True


def test_processing_without_token_counter_delta_is_not_aborted(monkeypatch):
    samples = 0

    def evidence(_router_url: str):
        nonlocal samples
        samples += 1
        active = samples > 1
        return {
            "health_ok": True,
            "health_status": 200,
            "queue_ok": True,
            "slots_ok": True,
            "metrics_ok": True,
            "resident_slots": 4,
            "user_max_in_flight": 4,
            "max_queued_requests": 8,
            "queue_timeout_s": 120,
            "active_global": int(active),
            "active_user": int(active),
            "active_background": 0,
            "queued_global": 0,
            "queued_user": 0,
            "queued_background": 0,
            "total_admitted": 11 if active else 10,
            "total_released": 10,
            "worker_busy": 0,
            "worker_total": 4,
            "slot_busy": 0,
            "slot_total": 4,
            "slot_progress": [],
            "requests_processing": int(active),
            "requests_deferred": 0,
            "prompt_tokens_total": 900,
            "tokens_predicted_total": 70,
            "n_decode_total": 0,
            "probe_errors": [],
        }

    def slow_http(_url: str, _payload: dict):
        # The router reports processing while prefill has not advanced the
        # aggregate prompt/decode counters yet.
        time.sleep(0.18)
        return ({"choices": [{"message": {"content": "ok"}}]}, {}, b"request", b"response")

    monkeypatch.setattr(CHECKER, "collect_review_evidence", evidence)
    monkeypatch.setattr(CHECKER, "http_json", slow_http)

    result = CHECKER.local_http_json_with_evidence(
        "http://127.0.0.1:11888/v1/chat/completions",
        {"model": "local-inference-11888"},
        "http://127.0.0.1:11888/v1",
        evidence_poll_s=0.02,
    )

    assert result[0]["choices"][0]["message"]["content"] == "ok"
    assert samples >= 4
    assert CHECKER._evidence_reports_in_flight_work({"requests_processing": 1}) is True


def _structured_output_error(*, request_id: str = "req-structured-error"):
    body = json.dumps({
        "error": {
            "code": "structured_output_failed",
            "type": "structured_output_failed",
            "message": "model did not return valid JSON",
        }
    }).encode()
    headers = {
        "x-request-id": request_id,
        "x-inference-route": "worker_error",
        "x-inference-adapter-id": "primus-inference-router",
        "x-inference-adapter-version": "router-contract-v1",
    }
    return urllib.error.HTTPError(
        "http://127.0.0.1:11888/v1/chat/completions",
        502,
        "Bad Gateway",
        headers,
        io.BytesIO(body),
    )


def test_structured_output_502_gets_one_bounded_local_retry(monkeypatch):
    calls = 0
    capacity_waits = []
    attempts = []

    def request(*_args):
        nonlocal calls
        calls += 1
        if calls == 1:
            # The observed Primus worker_error response omitted x-request-id;
            # the request hash is retained as the exact client-side locator.
            raise _structured_output_error(request_id="")
        return ({"choices": [{"message": {"content": "{}"}}]}, {}, b"req", b"resp")

    monkeypatch.setattr(CHECKER, "local_http_json_with_evidence", request)
    monkeypatch.setattr(
        CHECKER,
        "wait_for_local_capacity",
        lambda router, poll: capacity_waits.append((router, poll)) or {},
    )
    result = CHECKER.local_http_json_with_evidence_and_retries(
        "http://127.0.0.1:11888/v1/chat/completions",
        {"model": "local-inference-11888", "messages": []},
        "http://127.0.0.1:11888/v1",
        0.1,
        attempts,
    )

    assert calls == 2
    assert result[0]["choices"][0]["message"]["content"] == "{}"
    assert len(capacity_waits) == 1
    assert attempts[0]["error_type"] == "structured_output_failed"
    assert attempts[0]["http_status"] == 502
    assert attempts[0]["route_evidence_verified"] is True
    assert attempts[0]["request_id"] == ""
    assert attempts[0]["request_hash"] == CHECKER.sha256_bytes(
        json.dumps(
            {"model": "local-inference-11888", "messages": []},
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode()
    )


def test_structured_output_502_retries_are_capped_and_preserved(monkeypatch):
    calls = 0
    capacity_waits = []
    attempts = []

    def request(*_args):
        nonlocal calls
        calls += 1
        raise _structured_output_error(request_id=f"req-{calls}")

    monkeypatch.setattr(CHECKER, "local_http_json_with_evidence", request)
    monkeypatch.setattr(
        CHECKER,
        "wait_for_local_capacity",
        lambda *_args: capacity_waits.append(True) or {},
    )
    try:
        CHECKER.local_http_json_with_evidence_and_retries(
            "http://127.0.0.1:11888/v1/chat/completions",
            {"model": "local-inference-11888", "messages": []},
            "http://127.0.0.1:11888/v1",
            0.1,
            attempts,
        )
    except urllib.error.HTTPError as exc:
        assert exc.code == 502
        assert len(exc._primus_structured_output_retry_receipts) == 3
    else:
        raise AssertionError("persistent structured-output failures did not fail closed")

    assert calls == CHECKER.MAX_LOCAL_STRUCTURED_OUTPUT_RETRIES + 1 == 3
    assert len(capacity_waits) == 2
    assert [row["action"] for row in attempts] == [
        "retry",
        "retry",
        "exhausted_or_unverified",
    ]


def test_structured_output_error_without_local_route_proof_is_not_retried(monkeypatch):
    calls = 0
    attempts = []

    def request(*_args):
        nonlocal calls
        calls += 1
        error = _structured_output_error()
        error.headers = {"x-inference-route": "worker_error"}
        raise error

    monkeypatch.setattr(CHECKER, "local_http_json_with_evidence", request)
    monkeypatch.setattr(
        CHECKER,
        "wait_for_local_capacity",
        lambda *_args: (_ for _ in ()).throw(AssertionError("unverified route must not retry")),
    )
    try:
        CHECKER.local_http_json_with_evidence_and_retries(
            "http://127.0.0.1:11888/v1/chat/completions",
            {"model": "local-inference-11888", "messages": []},
            "http://127.0.0.1:11888/v1",
            0.1,
            attempts,
        )
    except urllib.error.HTTPError:
        pass
    else:
        raise AssertionError("unverified worker route was accepted")

    assert calls == 1
    assert attempts[0]["route_evidence_verified"] is False
    assert attempts[0]["action"] == "exhausted_or_unverified"


def test_unrelated_http_502_is_not_retried(monkeypatch):
    calls = 0
    attempts = []

    def request(*_args):
        nonlocal calls
        calls += 1
        raise urllib.error.HTTPError(
            "http://127.0.0.1:11888/v1/chat/completions",
            502,
            "Bad Gateway",
            {},
            io.BytesIO(b'{"error":{"type":"upstream_unavailable"}}'),
        )

    monkeypatch.setattr(CHECKER, "local_http_json_with_evidence", request)
    try:
        CHECKER.local_http_json_with_evidence_and_retries(
            "http://127.0.0.1:11888/v1/chat/completions",
            {"model": "local-inference-11888", "messages": []},
            "http://127.0.0.1:11888/v1",
            0.1,
            attempts,
        )
    except urllib.error.HTTPError:
        pass
    else:
        raise AssertionError("unrelated 502 was retried")

    assert calls == 1
    assert attempts == []
    assert CHECKER._evidence_reports_in_flight_work({"active_global": 1}) is False
