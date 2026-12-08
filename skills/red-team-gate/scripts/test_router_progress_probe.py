#!/usr/bin/env python3
"""Regression test for router-scoped progress probes."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-adversarial-code-checker"
loader = importlib.machinery.SourceFileLoader("adversarial_checker_probe_test", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = module
spec.loader.exec_module(module)


def main() -> int:
    json_urls: list[str] = []
    metrics_urls: list[str] = []

    def fake_json(url: str) -> dict[str, object]:
        json_urls.append(url)
        if url.endswith("/health"):
            return {"ok": True, "status": 200, "payload": {"status": "ok"}}
        if "/queue?" in url:
            return {
                "ok": True,
                "status": 200,
                "payload": {
                    "limits": {"resident_slots": 4},
                    "state": {"active_global": 0},
                    "worker_slots": {"total": 4, "busy": 0},
                },
            }
        if url.endswith("/slots"):
            return {"ok": True, "status": 200, "payload": []}
        raise AssertionError(f"unexpected router probe URL: {url}")

    def fake_metrics(url: str) -> dict[str, object]:
        metrics_urls.append(url)
        return {"ok": True, "status": 200, "values": {"tokens_predicted_total": 0}}

    original_json = module._probe_local_json
    original_metrics = module._probe_local_metrics
    try:
        module._probe_local_json = fake_json
        module._probe_local_metrics = fake_metrics
        evidence = module.collect_review_evidence("http://127.0.0.1:11888/v1")
    finally:
        module._probe_local_json = original_json
        module._probe_local_metrics = original_metrics

    assert json_urls == [
        "http://127.0.0.1:11888/health",
        "http://127.0.0.1:11888/queue?include_worker_slots=true",
        "http://127.0.0.1:11888/slots",
    ]
    assert metrics_urls == ["http://127.0.0.1:11888/metrics"]
    assert evidence["metrics_ok"] is True
    print("router-progress-probe: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
