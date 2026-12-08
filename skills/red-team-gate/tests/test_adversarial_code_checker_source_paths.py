"""Regression coverage for compact source-path decoding in the Gate checker."""
from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
import types
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
RUNTIME = REPO_ROOT / "skills" / "red-team-gate" / "runtime" / "primus-local-v1"
# The parser has no inference dependency. Stub only the launch-policy imports so
# this regression remains runnable in a minimal CPU-only checkout.
_inference = types.ModuleType("primus_inference_mode")
_inference.CANONICAL_LOCAL_MODEL = "local-inference-11888"
_inference.add_inference_mode = lambda *args, **kwargs: None
_inference.child_mode_args = lambda *args, **kwargs: []
_inference.parse_inference_args = lambda *args, **kwargs: None
_inference.validate_local_model_alias = lambda *args, **kwargs: None
sys.modules.setdefault("primus_inference_mode", _inference)
CHECKER_PATH = RUNTIME / "bin" / "primus-adversarial-code-checker"
_loader = SourceFileLoader("primus_adversarial_code_checker", str(CHECKER_PATH))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
if _spec is None:
    raise RuntimeError(f"cannot load Gate checker: {CHECKER_PATH}")
_checker = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _checker
_loader.exec_module(_checker)


class SourcePathDecoderTests(unittest.TestCase):
    def test_x_marker_preserves_unprefixed_path(self) -> None:
        encoded = "prefix_table=a:src/|b:tests/; path=x:.gitattributes entry_sha256_full=" + "a" * 64
        self.assertEqual(_checker._source_paths_from_diff(encoded), [".gitattributes"])

    def test_known_prefixes_and_unknown_colons_are_preserved(self) -> None:
        encoded = "\n".join((
            "prefix_table=a:src/|b:tests/; path=a:mail.py entry_sha256_full=" + "b" * 64,
            "prefix_table=a:src/|b:tests/; path=b:test_mail.py entry_sha256_full=" + "c" * 64,
            "prefix_table=a:src/|b:tests/; path=q:legacy:thing entry_sha256_full=" + "d" * 64,
        ))
        self.assertEqual(
            _checker._source_paths_from_diff(encoded),
            ["src/mail.py", "tests/test_mail.py", "q:legacy:thing"],
        )

    def test_structured_path_list_is_unchanged(self) -> None:
        self.assertEqual(
            _checker._source_paths_from_diff([{"path": ".gitattributes"}, {"path": "src/mail.py"}]),
            [".gitattributes", "src/mail.py"],
        )

    def test_invalid_list_values_do_not_become_fabricated_paths(self) -> None:
        self.assertEqual(
            _checker._source_paths_from_diff([None, 42, {"path": None}, {"path": " src/mail.py "}]),
            ["src/mail.py"],
        )


if __name__ == "__main__":
    unittest.main()
