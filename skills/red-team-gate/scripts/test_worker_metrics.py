"""Liveness regressions for the local gate checker."""
import io
import runpy
from pathlib import Path
from unittest.mock import patch

CHECKER = Path(__file__).resolve().parents[1] / "runtime/primus-local-v1/bin/primus-adversarial-code-checker"


def test_metrics_use_router_and_read_worker_namespace():
    checker = runpy.run_path(str(CHECKER))
    body = io.BytesIO(b"llamacpp:requests_processing 1\nllamacpp:tokens_predicted_total 123\n")
    body.status = 200
    url = "http://127.0.0.1:11888/metrics"
    with patch("urllib.request.build_opener") as opener:
        opener.return_value.open.return_value = body
        result = checker["_probe_local_metrics"](url)
        assert opener.return_value.open.call_args.args[0].full_url == url
    assert result["ok"] and result["values"]["tokens_predicted_total"] == 123


def test_one_new_admitted_task_remains_observable_until_release():
    checker = runpy.run_path(str(CHECKER))
    processing = checker["_new_admission_still_processing"]
    baseline = dict(queue_ok=True, slots_ok=True, total_admitted=4, total_released=4,
                    slot_progress=[dict(id=0, id_task=12, is_processing=False)])
    current = dict(baseline, total_admitted=5,
                   slot_progress=[dict(id=0, id_task=13, is_processing=True)])
    assert processing(baseline, current)
    assert not processing(baseline, dict(current, total_released=5))
    assert not processing(baseline, dict(current, slots_ok=False))
    assert not processing(baseline, dict(current, slot_progress=baseline["slot_progress"]))
    assert not processing(baseline, dict(current, total_admitted=6))
