"""Review entrypoints must reject cloud routes before reading packets or dispatching."""

import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
BIN = RUNTIME / "bin"
LIB = RUNTIME / "lib"

ENTRYPOINTS = (
    ("primus-adversarial-code-checker", ["--input", "/nonexistent-review-packet"]),
    ("primus-general-code-review", ["--input", "/nonexistent-review-packet", "--config", "/nonexistent-review-config", "--output", "/nonexistent-review-output", "--raw-dir", "/nonexistent-review-raw"]),
    ("primus-grumpy-reviewer", ["--input", "/nonexistent-review-packet"]),
    ("primus-grumpy-fast-checker", ["--input", "/nonexistent-review-packet"]),
)


@pytest.mark.parametrize("entrypoint,arguments", ENTRYPOINTS)
@pytest.mark.parametrize("mode", ["explicit", "inherited"])
def test_cloud_mode_is_rejected_before_packet_access(entrypoint, arguments, mode):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(LIB)
    env.pop("PRIMUS_CHECKER_MODEL", None)
    env.pop("PRIMUS_GRUMPY_MODEL", None)
    env["PRIMUS_INFERENCE_MODE"] = "cloud" if mode == "inherited" else "local"
    argv = [sys.executable, str(BIN / entrypoint), *arguments]
    if mode == "explicit":
        argv.append("--cloud")
    result = subprocess.run(argv, env=env, text=True, capture_output=True, check=False)
    assert result.returncode != 0
    assert "Red-Team Gate requires local inference" in result.stderr
    assert "No such file" not in result.stderr


def test_direct_checker_cloud_fallback_cannot_connect(monkeypatch):
    sys.path.insert(0, str(LIB))
    from importlib.machinery import SourceFileLoader
    loader = SourceFileLoader("local_only_checker_test", str(BIN / "primus-adversarial-code-checker"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    calls = []
    monkeypatch.setattr(checker, "http_json_with_headers", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(RuntimeError, match="cloud fallback is retired"):
        checker.attempt_review_cloud_fallback({"messages": [{"role": "user", "content": "source"}]})
    assert calls == []


def test_generic_argument_parser_rejects_cloud_even_without_the_wrapper(monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(LIB))
    from primus_inference_mode import add_inference_mode
    parser = argparse.ArgumentParser()
    add_inference_mode(parser)
    with pytest.raises(SystemExit):
        parser.parse_args(["--cloud"])
    assert "--cloud is not permitted" in capsys.readouterr().err
