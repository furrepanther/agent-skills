#!/usr/bin/env python3
"""Regression tests for fail-closed acceptance-status normalization."""

from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "primus-local-v1"
sys.path.insert(0, str(RUNTIME / "lib"))
ENTRYPOINT = RUNTIME / "bin" / "primus-adversarial-code-checker"
loader = SourceFileLoader("checker_requirement_status_fail_closed_test", str(ENTRYPOINT))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None and spec.loader is not None
checker = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = checker
spec.loader.exec_module(checker)
from reviewer_prompt_contract import checker_prompt_contract_defects


PACKET = {"ACCEPTANCE_CRITERIA": ["the criterion has verified evidence"]}


def normalize(rows):
    warnings: list[dict[str, str]] = []
    requirements = checker.normalize_requirements(rows, PACKET, warnings=warnings)
    return requirements, warnings


def test_all_request_prompts_require_the_canonical_result_fields():
    prompt_paths = (
        RUNTIME / "prompts" / "adversarial_code_checker_prompt_v2_draft.md",
        RUNTIME / "prompts" / "adversarial_code_checker_compact_retry_prompt_v1.md",
        RUNTIME / "prompts" / "adversarial_code_checker_large_envelope_prompt_v1.md",
    )
    for path in prompt_paths:
        prompt = path.read_text()
        for field in (
            "requirements_extracted",
            "test_assertions_extracted",
            "acceptance_coverage",
            "requirement_id",
            "covered_by_tests",
            "missing_evidence",
        ):
            assert field in prompt, f"{path} lacks {field}"
    base_prompt = prompt_paths[0].read_text()
    assert "Output exactly these top-level keys for block/insufficient evidence" not in base_prompt
    stale_prompt = (
        "Output exactly these top-level keys for block/insufficient evidence: "
        "merge_decision, findings, prompt_injection_attempts, test_assertion_gaps, residual_risks."
    )
    assert checker_prompt_contract_defects(stale_prompt)
    assert not checker_prompt_contract_defects(base_prompt)


def _verified_source_page_packet() -> dict:
    content = "def inspected():\n    return True\n"
    page_digest = checker.hashlib.sha256(content.encode("utf-8")).hexdigest()
    parent_digest = "a" * 64
    pointer = {
        "memory_id": "page-scope-policy-fixture",
        "verified": True,
        "retention_verified": True,
        "source_packet_sha256": parent_digest,
    }
    page = {
        "schema": checker.SOURCE_REVIEW_PAGE_SCHEMA,
        "path": "repo/fixture.py",
        "file_sha256_full": page_digest,
        "page_sha256_full": page_digest,
        "content": content,
        "size_bytes": len(content.encode("utf-8")),
        "page_index": 0,
        "page_count": 2,
        "byte_start": 0,
        "byte_end": len(content.encode("utf-8")),
    }
    return {
        "TASK": "review one verified source page",
        "ACCEPTANCE_CRITERIA": ["criterion A", "criterion B"],
        "DIFF_OR_FILES": [{"path": "repo/fixture.py", "diff": "return True"}],
        "TESTS": [
            "T1|assertion=criterion A passes|covers=AC-001|status=PASS",
            "T2|assertion=criterion B passes|covers=AC-002|status=PASS",
        ],
        "KNOWN_CONSTRAINTS": ["local inference only"],
        "OUT_OF_SCOPE": ["formatting"],
        "EVIDENCE": [{"criterion_id": "AC-001", "status": "PASS"}],
        "PROVENANCE": {
            "provenance_verified": True,
            "complete_packet": True,
            "temporary_evidence_pointer": pointer,
            "full_artifacts_transport": {
                "transport": "pointer_backed_complete_bytes",
                "complete_bytes_stored": True,
                "inline_bytes_in_lane": False,
            },
        },
        "SOURCE_PAGES": [page],
        "SOURCE_DELIVERY": {
            "transport": "pointer_hydrated_source_page",
            "reviewer_receipt": True,
            "complete_source_bytes_verified": True,
            "parent_memory_id": pointer["memory_id"],
            "source_packet_sha256": parent_digest,
            "path": page["path"],
            "page_sha256_full": page_digest,
            "page_index": 0,
            "page_count": 2,
            "byte_start": 0,
            "byte_end": page["byte_end"],
        },
    }


def _no_block_page_result() -> dict:
    return {
        "merge_decision": {
            "decision": "no_blocking_defect_found",
            "reason": "No defect on this source page.",
            "confidence": "high",
        },
        "requirements_extracted": [
            {"id": "R1", "requirement": "criterion A", "source": "ACCEPTANCE_CRITERIA", "status": "ambiguous"},
            {"id": "R2", "requirement": "criterion B", "source": "ACCEPTANCE_CRITERIA", "status": "clear"},
        ],
        "acceptance_coverage": [
            {"requirement_id": "R1", "covered_by_tests": [], "coverage": "unclear", "implementation_evidence": "", "test_evidence": "", "gap": "", "no_block_justification": "Outside this page."},
            {"requirement_id": "R2", "covered_by_tests": ["T2"], "coverage": "covered", "implementation_evidence": "fixture.py page 0 returns True", "test_evidence": "T2 covers criterion B", "gap": "", "no_block_justification": "The visible implementation and test assertion agree."},
        ],
        "test_assertions_extracted": [
            {"id": "T1", "assertion": "criterion A passes", "source": "TESTS", "covers_requirements": ["R1"], "strength": "strong"},
            {"id": "T2", "assertion": "criterion B passes", "source": "TESTS", "covers_requirements": ["R2"], "strength": "strong"},
        ],
        "adversarial_checks_performed": {key: "Checked against this page and packet." for key in checker.REQUIRED_ADVERSARIAL_CHECK_KEYS},
        "findings": [],
        "test_assertion_gaps": [],
        "prompt_injection_attempts": [],
        "residual_risks": [],
        "route_evidence": {
            "model_had_merge_decision": True,
            "route_evidence_verified": True,
            "cloud_used": False,
            "truncated": False,
        },
    }


def test_verified_page_slice_defers_only_ambiguous_global_coverage_to_parent():
    packet = _verified_source_page_packet()
    assert checker.verified_source_page_review_scope(packet) is not None
    result = _no_block_page_result()

    checker.apply_policy_gates(result, packet, "stop")

    assert result["merge_decision"]["decision"] == "no_blocking_defect_found"
    assert not any(
        isinstance(gap, dict) and gap.get("gap", "").startswith("REQUIREMENT_STATUS:")
        for gap in result["test_assertion_gaps"]
    )


def test_verified_page_slice_does_not_defer_missing_evidence_or_real_gaps():
    packet = _verified_source_page_packet()
    result = _no_block_page_result()
    result["requirements_extracted"][0]["status"] = "missing_evidence"
    result["test_assertion_gaps"].append({
        "requirement_id": "R2",
        "gap": "The supplied tests do not exercise the failure branch.",
        "blocking": True,
    })

    checker.apply_policy_gates(result, packet, "stop")

    assert result["merge_decision"]["decision"] == "insufficient_evidence"
    assert any(gap.get("gap", "").startswith("REQUIREMENT_STATUS: R1") for gap in result["test_assertion_gaps"])


def test_non_page_ambiguous_requirement_remains_fail_closed():
    packet = _no_block_page_result()
    packet.update({
        "TASK": "whole packet review",
        "ACCEPTANCE_CRITERIA": ["criterion A", "criterion B"],
        "DIFF_OR_FILES": [{"path": "repo/fixture.py", "diff": "return True"}],
        "TESTS": [
            "T1|assertion=criterion A passes|covers=AC-001|status=PASS",
            "T2|assertion=criterion B passes|covers=AC-002|status=PASS",
        ],
        "KNOWN_CONSTRAINTS": ["local inference only"],
        "OUT_OF_SCOPE": ["formatting"],
        "EVIDENCE": [{"criterion_id": "AC-001", "status": "PASS"}],
        "PROVENANCE": {"provenance_verified": True, "complete_packet": True},
    })
    result = _no_block_page_result()

    checker.apply_policy_gates(result, packet, "stop")

    assert result["merge_decision"]["decision"] == "insufficient_evidence"


def _assert_stale_prompt_contract_exits_before_router_dispatch(tmp_path: Path) -> None:
    packet_path = tmp_path / "input.json"
    packet_path.write_text(json.dumps({
        "TASK": "check a tiny function",
        "ACCEPTANCE_CRITERIA": ["add(1, 2) returns 3"],
        "DIFF_OR_FILES": [{"path": "add.py", "diff": "def add(a, b): return a + b"}],
        "TESTS": ["T1|assertion=add(1, 2) equals 3|covers=AC-001|status=PASS"],
        "KNOWN_CONSTRAINTS": ["no external calls"],
        "OUT_OF_SCOPE": ["performance benchmarking"],
        "PROVENANCE": {
            "repo_or_scope": "prompt-contract fixture",
            "base_revision": "fixture",
            "provenance_verified": True,
            "complete_packet": True,
        },
    }), encoding="utf-8")
    stale_prompt = tmp_path / "source-page-review-contract.md"
    stale_prompt.write_text(
        "Output exactly these top-level keys for block/insufficient evidence: "
        "merge_decision, findings, prompt_injection_attempts, test_assertion_gaps, residual_risks.\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "result.json"
    raw_path = tmp_path / "raw.json"
    original_argv = sys.argv
    original_router_call = checker.local_http_json_with_evidence
    route_calls = []

    def forbidden_router_call(*args, **kwargs):
        route_calls.append((args, kwargs))
        raise AssertionError("invalid prompt reached the inference router")

    sys.argv = [
        str(ENTRYPOINT),
        "--input", str(packet_path),
        "--prompt-file", str(stale_prompt),
        "--output", str(output_path),
        "--raw-output", str(raw_path),
        "--router-base-url", "http://127.0.0.1:11888/v1",
        "--model", "local-inference-11888",
        "--local",
    ]
    checker.local_http_json_with_evidence = forbidden_router_call
    try:
        return_code = checker.main()
    finally:
        sys.argv = original_argv
        checker.local_http_json_with_evidence = original_router_call
    assert return_code == 16
    assert route_calls == []
    report = json.loads(raw_path.read_text(encoding="utf-8"))
    assert report["status"] == "invalid_reviewer_prompt_contract"
    assert report["router_call_made"] is False


def test_stale_prompt_contract_exits_before_router_dispatch(tmp_path):
    _assert_stale_prompt_contract_exits_before_router_dispatch(tmp_path)


def test_missing_criterion_row_is_ambiguous():
    requirements, warnings = normalize([])
    assert requirements[0]["status"] == "ambiguous"
    assert any("omitted this acceptance criterion" in row["reason"] for row in warnings)


def test_unknown_or_missing_status_never_becomes_clear():
    for row in (
        {"id": "R1", "source": "acceptance_criteria", "status": "partially_evidenced"},
        {"id": "R1", "source": "acceptance_criteria"},
    ):
        requirements, warnings = normalize([row])
        assert requirements[0]["status"] == "ambiguous"
        assert warnings


def test_conflicting_duplicate_rows_keep_strictest_status():
    requirements, warnings = normalize([
        {"id": "R1", "source": "acceptance_criteria", "status": "clear"},
        {"id": "R1", "source": "acceptance_criteria", "status": "missing_evidence"},
    ])
    assert requirements[0]["status"] == "missing_evidence"
    assert any("conflicting requirement statuses" in row["reason"] for row in warnings)


def test_valid_clear_status_is_preserved():
    requirements, warnings = normalize([
        {"id": "R1", "source": "acceptance_criteria", "status": "clear"},
    ])
    assert requirements[0]["status"] == "clear"
    assert warnings == []


def test_nonclear_status_rejects_no_block_decision():
    result = {
        "merge_decision": {
            "decision": "no_blocking_defect_found",
            "reason": "model said clear",
            "confidence": "high",
        },
        "requirements_extracted": [{
            "id": "R1",
            "requirement": "the criterion has verified evidence",
            "source": "ACCEPTANCE_CRITERIA",
            "status": "ambiguous",
        }],
        "acceptance_coverage": [{
            "requirement_id": "R1",
            "covered_by_tests": ["T1"],
            "coverage": "covered",
            "implementation_evidence": "implementation excerpt",
            "test_evidence": "T1 evidence",
            "gap": "",
            "no_block_justification": "evidence is complete",
        }],
        "test_assertions_extracted": [{
            "id": "T1",
            "covers_requirements": ["R1"],
            "source": "packet",
        }],
        "test_assertion_gaps": [],
        "findings": [],
        "adversarial_checks_performed": {
            key: "checked" for key in checker.REQUIRED_ADVERSARIAL_CHECK_KEYS
        },
        "route_evidence": {"model_had_merge_decision": True},
    }
    packet = {
        "TASK": "review the criterion evidence",
        "ACCEPTANCE_CRITERIA": ["the criterion has verified evidence"],
        "DIFF_OR_FILES": "verified source bytes",
        "TESTS": ["T1 criterion=R1 assertion=verified evidence is present observed=pass"],
        "KNOWN_CONSTRAINTS": ["preserve the evidence boundary"],
        "PROVENANCE": {"provenance_verified": True, "complete_packet": True},
    }

    checker.apply_policy_gates(result, packet, "stop")
    assert result["merge_decision"]["decision"] == "insufficient_evidence"
    assert any(
        gap["gap"].startswith("REQUIREMENT_STATUS: R1") and gap["blocking"]
        for gap in result["test_assertion_gaps"]
    )


def test_coerce_result_preserves_explicit_insufficient_evidence():
    packet = _verified_source_page_packet()
    original_reason = "The visible page cannot establish the complete decision."
    base = _no_block_page_result()
    cases = (
        [],
        [{
            "id": "F1",
            "severity": "Low",
            "title": "Nonblocking reviewer note",
            "description": "A conservative reviewer note remains unresolved.",
            "file": "repo/fixture.py",
            "line": 1,
            "recommendation": "Retain the note for parent adjudication.",
            "blocking": False,
            "why_not_noise": "It records why the reviewer could not conclude.",
        }],
    )
    for findings in cases:
        model_result = copy.deepcopy(base)
        model_result["merge_decision"] = {
            "decision": "insufficient_evidence",
            "reason": original_reason,
            "confidence": "high",
        }
        model_result["findings"] = findings
        result = checker.coerce_result(
            model_result,
            packet=packet,
            packet_id="fixture-packet",
            packet_hash="a" * 64,
            route={"model_had_merge_decision": True, "route_evidence_verified": True},
            finish_reason="stop",
        )

        assert result["merge_decision"]["decision"] == "insufficient_evidence"
        assert result["merge_decision"]["reason"] == original_reason


def policy_result():
    return {
        "merge_decision": {
            "decision": "no_blocking_defect_found",
            "reason": "all criteria are evidenced",
            "confidence": "high",
        },
        "requirements_extracted": [{
            "id": "R1",
            "requirement": "the criterion has verified evidence",
            "source": "ACCEPTANCE_CRITERIA",
            "status": "clear",
        }],
        "acceptance_coverage": [{
            "requirement_id": "R1",
            "covered_by_tests": ["T1"],
            "coverage": "covered",
            "implementation_evidence": "implementation excerpt",
            "test_evidence": "T1 evidence",
            "gap": "",
            "no_block_justification": "evidence is complete",
        }],
        "test_assertions_extracted": [{
            "id": "T1",
            "assertion": "the exact behavior is checked",
            "covers_requirements": ["R1"],
            "strength": "strong",
            "source": "packet",
        }],
        "test_assertion_gaps": [],
        "findings": [],
        "residual_risks": [],
        "adversarial_checks_performed": {
            key: "checked" for key in checker.REQUIRED_ADVERSARIAL_CHECK_KEYS
        },
        "route_evidence": {
            "model_had_merge_decision": True,
            "route_evidence_verified": True,
        },
    }


def test_unresolved_gaps_risks_and_findings_reject_no_block():
    packet = {
        "TASK": "review the criterion evidence",
        "ACCEPTANCE_CRITERIA": ["the criterion has verified evidence"],
        "DIFF_OR_FILES": "verified source bytes",
        "TESTS": ["T1 criterion=R1 assertion=verified evidence is present observed=pass"],
        "KNOWN_CONSTRAINTS": ["preserve the evidence boundary"],
        "PROVENANCE": {"provenance_verified": True, "complete_packet": True},
    }
    cases = (
        ("gap", "unresolved test assertion gap"),
        ("risk", "unresolved residual risk"),
        ("finding", "finding(s) without an explicit disposition"),
        ("weak_coverage", "weak acceptance coverage"),
        ("weak_test", "lacks a strong packet-bound test assertion"),
    )
    for case, expected_reason in cases:
        result = policy_result()
        if case == "gap":
            result["test_assertion_gaps"].append({
                "requirement_id": "R1",
                "gap": "reviewer could not verify an edge case",
                "blocking": False,
            })
        elif case == "risk":
            result["residual_risks"].append("an unverified edge case remains")
        elif case == "finding":
            result["findings"].append({"id": "F1", "blocking": False})
        elif case == "weak_coverage":
            result["acceptance_coverage"][0]["coverage"] = "weakly_covered"
        elif case == "weak_test":
            result["test_assertions_extracted"][0]["strength"] = "weak"

        checker.apply_policy_gates(result, packet, "stop")
        assert result["merge_decision"]["decision"] == "insufficient_evidence", case
        assert expected_reason in result["merge_decision"]["reason"], case


def test_coerce_result_surfaces_unknown_status_as_blocking_gap():
    model_result = {
        "merge_decision": {
            "decision": "no_blocking_defect_found",
            "reason": "review complete",
            "confidence": "high",
        },
        "requirements_extracted": [{
            "id": "R1",
            "requirement": "the criterion has verified evidence",
            "source": "acceptance_criteria",
            "status": "partially_evidenced",
        }],
        "test_assertions_extracted": [],
        "acceptance_coverage": [],
        "findings": [],
        "test_assertion_gaps": [],
        "adversarial_checks_performed": {
            key: "checked" for key in checker.REQUIRED_ADVERSARIAL_CHECK_KEYS
        },
    }
    packet = {
        "TASK": "review the criterion evidence",
        "ACCEPTANCE_CRITERIA": ["the criterion has verified evidence"],
        "DIFF_OR_FILES": "verified source bytes",
        "TESTS": ["T1 criterion=R1 assertion=verified evidence is present observed=pass"],
        "KNOWN_CONSTRAINTS": ["preserve the evidence boundary"],
        "PROVENANCE": {
            "repo_or_scope": "test fixture",
            "base_revision": "fixture-revision",
            "provenance_verified": True,
            "complete_packet": True,
        },
    }
    result = checker.coerce_result(
        model_result,
        packet=packet,
        packet_id="fixture-packet",
        packet_hash="a" * 64,
        route={"model_had_merge_decision": True, "route_evidence_verified": True},
        finish_reason="stop",
    )

    assert result["requirements_extracted"][0]["status"] == "ambiguous"
    assert result["merge_decision"]["decision"] == "insufficient_evidence"
    assert any(
        gap["gap"].startswith("REVIEWER_OUTPUT_CONTRACT: R1:") and gap["blocking"]
        for gap in result["test_assertion_gaps"]
    )
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        checker.emit_reviewer_output_warnings(result)
    events = [json.loads(line) for line in stderr.getvalue().splitlines()]
    assert events[0]["event"] == "reviewer_output_contract_warning"
    assert events[0]["blocking"] is True


def main() -> int:
    test_all_request_prompts_require_the_canonical_result_fields()
    with tempfile.TemporaryDirectory(prefix="checker-prompt-contract-") as directory:
        _assert_stale_prompt_contract_exits_before_router_dispatch(Path(directory))
    test_missing_criterion_row_is_ambiguous()
    test_unknown_or_missing_status_never_becomes_clear()
    test_conflicting_duplicate_rows_keep_strictest_status()
    test_valid_clear_status_is_preserved()
    test_nonclear_status_rejects_no_block_decision()
    test_coerce_result_preserves_explicit_insufficient_evidence()
    test_unresolved_gaps_risks_and_findings_reject_no_block()
    test_coerce_result_surfaces_unknown_status_as_blocking_gap()
    print("checker-requirement-status-fail-closed: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
