#!/usr/bin/env python3
"""Regression tests for typed acceptance/test binding in the local checker."""

from __future__ import annotations

import hashlib
import importlib.util
from importlib.machinery import SourceFileLoader
import json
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

CHECKER_ENTRYPOINT = RUNTIME / "bin" / "primus-adversarial-code-checker"
CHECKER_LOADER = SourceFileLoader(
    "primus_adversarial_code_checker_source_samples_test", str(CHECKER_ENTRYPOINT)
)
CHECKER_SPEC = importlib.util.spec_from_loader(CHECKER_LOADER.name, CHECKER_LOADER)
assert CHECKER_SPEC is not None and CHECKER_SPEC.loader is not None
CHECKER = importlib.util.module_from_spec(CHECKER_SPEC)
sys.modules[CHECKER_LOADER.name] = CHECKER
CHECKER_SPEC.loader.exec_module(CHECKER)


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

    sample_rows = [
        {
            "path": "production/deployment/memory_fabric_release.sha256",
            "sample": "manifest bytes",
        },
        {"path": "tools/memory_fabric/memory_fabric.py", "sample": "source bytes"},
    ]
    indexed_samples = "\n".join(
        f"{index}\t{json.dumps(row['sample'], ensure_ascii=False, separators=(',', ':'))}"
        for index, row in enumerate(sample_rows)
    )
    sample_wire = json.dumps(
        sample_rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    sample_bytes_wire = json.dumps(
        [row["sample"] for row in sample_rows],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    sample_paths_wire = json.dumps(
        [row["path"] for row in sample_rows],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    diff_index = "\n".join(
        [
            "complete_evidence_index=yes; mode=entry_list; entries=2; "
            "all_items_listed=yes; prefix_table=m:mcp-agent-mail/|a:agent-mail-link/|s:SimpleMem/;",
            *(
                f"[{index + 1}/2] path=x:{row['path']} "
                f"entry_sha256_full={'a' * 64}"
                for index, row in enumerate(sample_rows)
            ),
        ]
    )
    sample_packet = {
        "DIFF_OR_FILES": diff_index,
        "SOURCE_FILE_SAMPLES": indexed_samples,
        "SOURCE_DELIVERY": {
            "file_sample_coverage": "all_changed_files",
            "file_sample_count": len(sample_rows),
            "file_sample_bytes_per_file": CHECKER.SOURCE_FILE_SAMPLE_MAX_BYTES,
            "file_sample_total_bytes": sum(
                len(row["sample"].encode("utf-8")) for row in sample_rows
            ),
            "file_sample_coverage_sha256": hashlib.sha256(sample_wire).hexdigest(),
            "file_sample_bytes_sha256": hashlib.sha256(sample_bytes_wire).hexdigest(),
            "file_sample_paths_sha256": hashlib.sha256(sample_paths_wire).hexdigest(),
            "file_sample_order": "DIFF_OR_FILES.complete_index_order",
        },
    }
    assert CHECKER._source_file_sample_delivery_defects(sample_packet) == []

    print("checker-packet-contract: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
