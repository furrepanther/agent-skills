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
    schema = {"type": "object", "additionalProperties": False}
    payload = module.build_checker_payload(
        model="local-inference-11888", messages=[], temperature=0,
        max_tokens=512, schema=schema,
    )
    assert payload["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "review_result", "strict": True, "schema": schema},
    }

    receipt_request = module.build_checker_payload(
        model="local-inference-11888", messages=[], temperature=0,
        max_tokens=512, schema=schema, normalized_receipt=True,
    )
    assert receipt_request["response_format"] == {"type": "json_object"}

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

    # Unknown path prefixes are encoded as x:<full-path>. The child checker
    # must strip only that marker so indexed sample paths and their digests
    # remain identical to the producer's full artifact paths.
    exact_path = "skills/red-team-gate/runtime/primus-local-v1/bin/example.py"
    compact_index = (
        "complete_evidence_index=yes; mode=entry_list; entries=1; all_items_listed=yes; "
        "prefix_table=m:mcp-agent-mail/|a:agent-mail-link/|s:SimpleMem/\n"
        f"[1/1] path=x:{exact_path} entry_sha256_full={'a' * 64} entry_sha256_full_len=64"
    )
    assert module._source_paths_from_diff(compact_index) == [exact_path]
    samples = [{"path": exact_path, "sample": "#!/usr/bin/env python3\n"}]
    sample_wire = '0\t"#!/usr/bin/env python3\\n"'
    delivery = {
        "file_sample_coverage": "all_changed_files",
        "file_sample_count": 1,
        "file_sample_bytes_per_file": module.SOURCE_FILE_SAMPLE_MAX_BYTES,
        "file_sample_total_bytes": len(samples[0]["sample"].encode("utf-8")),
        "file_sample_coverage_sha256": module.hashlib.sha256(
            module.json.dumps(samples, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "file_sample_bytes_sha256": module.hashlib.sha256(
            module.json.dumps([samples[0]["sample"]], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "file_sample_paths_sha256": module.hashlib.sha256(
            module.json.dumps([exact_path], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "file_sample_order": "DIFF_OR_FILES.complete_index_order",
    }
    assert module._source_file_sample_delivery_defects({
        "DIFF_OR_FILES": compact_index,
        "SOURCE_FILE_SAMPLES": sample_wire,
        "SOURCE_DELIVERY": delivery,
    }) == []
    print("checker-packet-contract: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
