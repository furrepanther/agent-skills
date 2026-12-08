#!/usr/bin/env python3
"""Regression tests for typed acceptance/test binding in the local checker."""

from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
LIB = RUNTIME / "lib"
ENTRYPOINT = RUNTIME / "bin" / "primus-adversarial-code-checker"
sys.path.insert(0, str(LIB))
loader = SourceFileLoader("primus_adversarial_code_checker_contract_test", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = module
spec.loader.exec_module(module)


def main() -> int:
    packet = {
        "ACCEPTANCE_CRITERIA": [
            {"criterion_id": "AC-001", "text": "source bytes are verified"},
            {"criterion_id": "AC-002", "text": "routing fails closed"},
        ],
        "TESTS": [
            "T-001 criterion=AC-001 assertion=source receipt is exact; observed=pass",
            "T-002 criterion=AC-002 assertion=stale peer is rejected; observed=pass",
            "T-007 scope=adversarial assertion=all hostile paths are reviewed; observed=pass",
        ],
    }
    requirements = module.packet_requirements(packet)
    assert [row["id"] for row in requirements] == ["R1", "R2"]
    assert requirements[0]["requirement"] == "source bytes are verified"

    tests = module.scaffold_tests(packet, requirements)
    assert [row["id"] for row in tests] == ["T1", "T2", "T7"]
    assert tests[0]["covers_requirements"] == ["R1"]
    assert tests[1]["covers_requirements"] == ["R2"]
    assert tests[2]["covers_requirements"] == []

    coverage = module.normalize_coverage(
        [
            {
                "requirement_id": "AC-001",
                "covered_by_tests": ["T1"],
                "coverage": "covered",
                "implementation_evidence": "receipt is verified",
                "test_evidence": "T1 passes",
                "gap": "",
                "no_block_justification": "evidence is explicit",
            }
        ],
        requirements,
        tests,
    )
    assert coverage[0]["requirement_id"] == "R1"
    assert coverage[0]["covered_by_tests"] == ["T1"]
    print("checker-packet-contract: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
