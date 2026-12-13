#!/usr/bin/env python3
"""Regression checks for role-specific prompts and evidence-based findings."""

from __future__ import annotations

import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import jsonschema


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))
from reviewer_prompt_contract import checker_prompt_contract_defects, documentation_prompt_contract_defects

loader = SourceFileLoader("gate_checker_contract_regressions", str(ROOT / "bin" / "primus-adversarial-code-checker"))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
checker = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = checker
spec.loader.exec_module(checker)


def main() -> int:
    grumpy_prompt = (ROOT / "prompts" / "grumpy_reviewer_compact_prompt_v1.md").read_text()
    doc_prompt = (ROOT / "prompts" / "inline_code_documenter_prompt_v0_1.md").read_text()
    assert checker_prompt_contract_defects(grumpy_prompt) == []
    assert documentation_prompt_contract_defects(doc_prompt) == []
    assert documentation_prompt_contract_defects("return summary only")

    schema = json.loads((ROOT / "schemas" / "grumpy_compact_response_schema_v1.json").read_text())
    sample = {
        "requirements_extracted": [{"id": "R1", "requirement": "preserve source", "source": "AC-001", "status": "clear"}],
        "test_assertions_extracted": [{"id": "T1", "assertion": "source delivered", "source": "TESTS", "covers_requirements": ["R1"], "strength": "strong"}],
        "findings": [],
        "merge_decision": {"decision": "no_blocking_defect_found", "reason": "covered", "confidence": "high"},
        "acceptance_coverage": [{"requirement_id": "R1", "covered_by_tests": ["T1"], "coverage": "covered", "implementation_evidence": "source", "test_evidence": "T1", "gap": "", "no_block_justification": "verified"}],
        "adversarial_checks_performed": {key: "checked" for key in checker.REQUIRED_ADVERSARIAL_CHECK_KEYS},
    }
    jsonschema.Draft202012Validator(schema).validate(sample)
    # A detailed, bounded explanation must survive intact instead of being
    # rejected solely because it exceeds the former 130-character limit.
    detailed = json.loads(json.dumps(sample))
    detailed["acceptance_coverage"][0]["implementation_evidence"] = "e" * 180
    jsonschema.Draft202012Validator(schema).validate(detailed)
    detailed["acceptance_coverage"][0]["implementation_evidence"] = "e" * 1025
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(detailed))

    # An insufficient-evidence report need not justify a no-block outcome;
    # a no-block result still must supply that justification for each item.
    incomplete = json.loads(json.dumps(sample))
    incomplete["merge_decision"]["decision"] = "insufficient_evidence"
    del incomplete["acceptance_coverage"][0]["no_block_justification"]
    jsonschema.Draft202012Validator(schema).validate(incomplete)
    incomplete["merge_decision"]["decision"] = "no_blocking_defect_found"
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(incomplete))
    malformed = dict(sample)
    malformed.pop("requirements_extracted")
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(malformed))

    clean = {"DIFF_OR_FILES": [{"path": "a.py", "diff": "def one():\n    try:\n        work()\n    except Exception:\n        return {'ok': False}\n\ndef two(pass_fds):\n    return {'ok': True}\n"}]}
    broken = {"DIFF_OR_FILES": [{"path": "a.py", "diff": "def one():\n    try:\n        work()\n    except Exception:\n        pass\n    return {'ok': True}\n"}]}
    assert not checker._swallowed_exception_returns_success(clean["DIFF_OR_FILES"])
    assert checker._swallowed_exception_returns_success(broken["DIFF_OR_FILES"])
    assert not any("swallows failure" in x.get("observed_evidence", "") for x in checker.append_deterministic_policy_findings([], clean))
    assert any("swallows failure" in x.get("observed_evidence", "") for x in checker.append_deterministic_policy_findings([], broken))
    many = [{"id": f"F{i}", "severity": "Low", "blocking": False, "observed_evidence": f"finding {i}"} for i in range(5)]
    assert len(checker.append_deterministic_policy_findings(many, clean)) == 5
    assert "maxItems" not in schema["properties"]["findings"]

    doc_schema = json.loads((ROOT / "schemas" / "inline_code_documenter_result_schema_v0_1.json").read_text())
    try:
        checker.prepare_local_checker_request(
            model="local-inference-11888", prompt=doc_prompt, user_content="x" * 70_000,
            packet={}, temperature=0.0, max_tokens=768, response_schema=doc_schema,
        )
    except checker.LocalReviewRequestEnvelopeTooLarge as exc:
        assert "schema-changing compaction refused" in str(exc)
    else:
        raise AssertionError("oversized documentation request silently changed schema")
    print("reviewer-contract-regressions: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
