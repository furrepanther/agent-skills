"""A page receipt must describe bytes actually present in the child request."""

import copy
import hashlib
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

import pytest
import jsonschema


ROOT = Path(__file__).resolve().parents[1] / "runtime" / "primus-local-v1"
sys.path.insert(0, str(ROOT / "lib"))


def _load(name, executable):
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / "bin" / executable))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


parent = _load("page_wire_parent", "primus-general-code-review")
checker = _load("page_wire_checker", "primus-adversarial-code-checker")


def _packet():
    path = "repo/á-example.py"
    content = "def f():\n    return 'α'\n" * 40
    artifact = {"path": path, "content": content,
                "file_sha256_full": hashlib.sha256(content.encode()).hexdigest()}
    pages = parent._source_review_pages_from_artifacts([artifact], page_bytes=256)
    samples, digest = parent._source_file_samples_from_artifacts([artifact])
    pointer = {"memory_id": "example-parent", "verified": True,
               "retention_verified": True, "source_packet_sha256": "a" * 64}
    packet = {
        "TASK": "Review source.", "ACCEPTANCE_CRITERIA": ["Inspect page."],
        "DIFF_OR_FILES": [{"path": path, "diff": "return 'α'"}],
        "TESTS": ["page test"], "EVIDENCE": ["page evidence"],
        "KNOWN_CONSTRAINTS": ["local only"], "OUT_OF_SCOPE": ["deployment"],
        "PROVENANCE": {"provenance_verified": True, "complete_packet": True,
                       "temporary_evidence_pointer": pointer,
                       "full_artifacts_transport": {
                           "transport": "pointer_backed_complete_bytes",
                           "complete_bytes_stored": True, "inline_bytes_in_lane": False,
                           "artifact_refs": [path],
                           "file_sha256_full": [artifact["file_sha256_full"]]}},
    }
    return parent._attach_source_review_page(
        packet, pointer=pointer, source_page=pages[1], source_samples=samples,
        source_samples_sha256=digest, lane_id="solid_snake_hidden_path_reliability")


def _route(page, delivery=None):
    route = {
        "lane_id": "solid_snake_hidden_path_reliability",
        "router_url": "http://127.0.0.1:11888/v1", "adapter_id": "primus-inference-router",
        "adapter_version": "router-contract-v1", "model_alias": parent.DEFAULT_GRUMPY_MODEL,
        "cloud_used": False, "direct_backend_used": False, "route_evidence_verified": True,
        "route_header_consistent": True, "router_input_integrity": "unchunked-v1",
        "request_id": "request-1", "evidence_ref": "route-1",
        "route_evidence_present": True, "source_page": parent.source_page_receipt(page),
    }
    if delivery is not None:
        route["source_delivery"] = delivery
    return route


def _wire(packet):
    user = checker.build_user_content(packet, "fixture-id", "f" * 64)
    payload = {"messages": [{"role": "system", "content": "review"},
                            {"role": "user", "content": user}]}
    return json.loads(json.dumps(payload, ensure_ascii=True))


def test_page_route_without_child_byte_receipt_is_not_coverage():
    packet = _packet()
    assert not parent.local_route_receipt_valid(_route(packet["SOURCE_PAGES"][0]))


@pytest.mark.parametrize("field,bad_value", [("size_bytes", 256.0), ("complete_file", "false")])
def test_child_independently_rejects_untyped_page_metadata(field, bad_value):
    packet = _packet()
    packet["SOURCE_PAGES"][0][field] = bad_value
    assert checker._source_review_page_delivery_defects(packet)
    assert checker.verified_source_page_review_scope(packet) is None


def test_actual_wire_page_is_attested_and_matches_parent_plan():
    packet = _packet()
    receipt = checker.source_page_delivery_receipt(_wire(packet), packet)
    assert parent.local_route_receipt_valid(_route(packet["SOURCE_PAGES"][0], receipt))
    assert receipt["sha256"] == packet["SOURCE_PAGES"][0]["page_sha256_full"]
    assert receipt["size_bytes"] == packet["SOURCE_PAGES"][0]["size_bytes"]
    schema = json.loads((ROOT / "schemas" / "adversarial_code_checker_result_schema_v1_draft.json").read_text())
    jsonschema.Draft202012Validator(schema["properties"]["route_evidence"]["properties"]["source_delivery"]).validate(receipt)


def test_page_reviewer_receives_gate_execution_evidence():
    packet = _packet()
    evidence = {"current_lane": "solid_snake", "prior_route_receipts": [{"request_id": "fixture"}]}
    packet["GATE_EXECUTION_EVIDENCE"] = evidence
    wire = _wire(packet)
    metadata, _ = wire["messages"][1]["content"].split(checker.SOURCE_PAGE_BYTES_MARKER, 1)
    assert json.loads(metadata)["review_packet"]["GATE_EXECUTION_EVIDENCE"] == evidence
    assert checker.source_page_delivery_receipt(wire, packet)["complete"] is True


@pytest.mark.parametrize("mutation", ["missing", "content", "scope", "wrong_role", "gate_evidence"])
def test_child_rejects_missing_changed_or_misdirected_wire_bytes(mutation):
    packet = _packet()
    if mutation == "gate_evidence":
        packet["GATE_EXECUTION_EVIDENCE"] = {"current_lane": "expected-lane"}
    wire = _wire(packet)
    if mutation == "missing":
        wire["messages"][1]["content"] = "metadata only"
    elif mutation == "content":
        wire["messages"][1]["content"] += "tampered"
    elif mutation == "scope":
        wire["messages"][1]["content"] = wire["messages"][1]["content"].replace(
            '"page_index":1', '"page_index":2', 1)
    elif mutation == "wrong_role":
        wire["messages"][1]["role"] = "assistant"
    else:
        wire["messages"][1]["content"] = wire["messages"][1]["content"].replace(
            '"expected-lane"', '"tampered-lane"', 1)
    with pytest.raises(ValueError):
        checker.source_page_delivery_receipt(wire, packet)


@pytest.mark.parametrize("field", ["sha256", "size_bytes", "page_index", "path", "byte_start", "file_sha256_full"])
def test_parent_rejects_receipt_for_a_different_page(field):
    packet = _packet()
    page = packet["SOURCE_PAGES"][0]
    receipt = checker.source_page_delivery_receipt(_wire(packet), packet)
    damaged = copy.deepcopy(receipt)
    damaged[field] = "x" if isinstance(damaged[field], str) else damaged[field] + 1
    assert not parent.local_route_receipt_valid(_route(page, damaged))


@pytest.mark.parametrize("use_default_schema", [False, True])
def test_checker_main_emits_receipt_for_the_sent_page(monkeypatch, tmp_path, use_default_schema):
    packet = _packet()
    input_path, prompt_path = tmp_path / "input.json", tmp_path / "prompt.md"
    schema_path, output_path = tmp_path / "schema.json", tmp_path / "output.json"
    route_path = tmp_path / "route.json"
    input_path.write_text(json.dumps(packet), encoding="utf-8")
    prompt_path.write_text("local review", encoding="utf-8")
    schema_path.write_text('{"type":"object"}', encoding="utf-8")
    captured = []

    def fake_local_request(url, payload, router, poll, attempts):
        captured.append(payload)
        response = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
        headers = {"x-request-id": "fixture-request", "x-inference-route": "worker",
                   "x-inference-adapter-id": checker.EXPECTED_LOCAL_ROUTER_ADAPTER_ID,
                   "x-inference-adapter-version": checker.EXPECTED_LOCAL_ROUTER_ADAPTER_VERSION,
                   "x-inference-router-input-integrity": "unchunked-v1"}
        body = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode()
        return response, headers, body, json.dumps(response).encode()

    monkeypatch.setattr(checker, "checker_prompt_contract_defects", lambda prompt: [])
    monkeypatch.setattr(checker, "local_http_json_with_evidence_and_retries", fake_local_request)
    selected_schema = checker.DEFAULT_SCHEMA if use_default_schema else schema_path
    monkeypatch.setattr(sys, "argv", ["checker", "--input", str(input_path),
                                    "--output", str(output_path), "--prompt-file", str(prompt_path),
                                    "--schema-file", str(selected_schema),
                                    "--route-receipt-output", str(route_path)])
    assert checker.main() == 0
    route = json.loads(route_path.read_text())
    assert len(captured) == 1
    schema = json.loads((ROOT / "schemas" / "adversarial_code_checker_result_schema_v1_draft.json").read_text())
    jsonschema.Draft202012Validator(schema["properties"]["route_evidence"]).validate(route)
    from_file, error = parent.load_local_route_receipt(
        route_path, lane_id="inline_documentation", source_page=packet["SOURCE_PAGES"][0])
    assert error == "" and parent.local_route_receipt_valid(from_file)
    wrong_page = copy.deepcopy(packet["SOURCE_PAGES"][0])
    wrong_page["page_index"] += 1
    _, error = parent.load_local_route_receipt(
        route_path, lane_id="inline_documentation", source_page=wrong_page)
    assert error == "unverified local route"
    route["route_evidence_present"] = True
    route["source_page"] = parent.source_page_receipt(packet["SOURCE_PAGES"][0])
    assert parent.local_route_receipt_valid(route)
    assert route["source_delivery"]["sha256"] == packet["SOURCE_PAGES"][0]["page_sha256_full"]
    if use_default_schema:
        result = json.loads(output_path.read_text())
        assert result["route_evidence"]["source_delivery"] == route["source_delivery"]
        receipt = parent.route_receipt_for_dispatch_attempt(
            output_path, lane_id="solid_snake_hidden_path_reliability",
            source_page=packet["SOURCE_PAGES"][0], attempt="initial")
        assert parent.local_route_receipt_valid(receipt)


@pytest.mark.parametrize("tamper", ["both", "payload_only", "body_only"])
def test_tampered_request_is_rejected_before_local_dispatch(monkeypatch, tmp_path, tamper):
    packet = _packet()
    input_path, prompt_path = tmp_path / "input.json", tmp_path / "prompt.md"
    schema_path = tmp_path / "schema.json"
    input_path.write_text(json.dumps(packet), encoding="utf-8")
    prompt_path.write_text("local review", encoding="utf-8")
    schema_path.write_text('{"type":"object"}', encoding="utf-8")
    original_prepare = checker.prepare_local_checker_request
    calls = []

    def prepare_tampered(**kwargs):
        payload, body, mode, original_size = original_prepare(**kwargs)
        if tamper in {"both", "payload_only"}:
            payload["messages"][1]["content"] += "wrong bytes"
        if tamper in {"both", "body_only"}:
            changed = copy.deepcopy(payload)
            if tamper == "body_only":
                changed["messages"][1]["content"] += "wrong bytes"
            body = json.dumps(changed, ensure_ascii=True, separators=(",", ":")).encode()
        return payload, body, mode, original_size

    monkeypatch.setattr(checker, "checker_prompt_contract_defects", lambda prompt: [])
    monkeypatch.setattr(checker, "prepare_local_checker_request", prepare_tampered)
    monkeypatch.setattr(checker, "local_http_json_with_evidence_and_retries", lambda *args: calls.append(args))
    monkeypatch.setattr(sys, "argv", ["checker", "--input", str(input_path),
                                    "--prompt-file", str(prompt_path), "--schema-file", str(schema_path)])
    with pytest.raises(SystemExit, match="before dispatch"):
        checker.main()
    assert calls == []


def test_grumpy_handoff_rejects_parent_only_page_claim():
    packet = _packet()
    page = packet["SOURCE_PAGES"][0]
    expected = parent.source_page_receipt(page)
    lane = {"lane_id": "solid_snake_hidden_path_reliability", "status": "ok",
            "decision": "no_blocking_defect_found", "blocking_findings": 0,
            "route_receipts": [_route(page)],
            "source_page_coverage": {"complete": True, "expected_page_count": 1,
                                     "expected_route_receipt_count": 1},
            "findings_summary": [], "reviewer_findings": []}
    grumpy = parent.build_grumpy_packet({"TASK": "Review page."}, [lane], 1800, 500, 120,
                                        source_page_review_plan=[expected])
    assert grumpy["GATE_EXECUTION_EVIDENCE"]["all_lane_receipts_present"] is False
    lane["route_receipts"][0]["source_delivery"] = checker.source_page_delivery_receipt(_wire(packet), packet)
    grumpy = parent.build_grumpy_packet({"TASK": "Review page."}, [lane], 1800, 500, 120,
                                        source_page_review_plan=[expected])
    assert grumpy["GATE_EXECUTION_EVIDENCE"]["all_lane_receipts_present"] is True


def test_checker_main_accepts_empty_page_fields_on_inline_review(monkeypatch, tmp_path):
    packet = _packet()
    packet["SOURCE_PAGES"] = ""
    packet["SOURCE_DELIVERY"] = ""
    packet["SOURCE_FILE_SAMPLES"] = ""
    input_path, prompt_path = tmp_path / "input.json", tmp_path / "prompt.md"
    schema_path, output_path = tmp_path / "schema.json", tmp_path / "output.json"
    input_path.write_text(json.dumps(packet), encoding="utf-8")
    prompt_path.write_text("local review", encoding="utf-8")
    schema_path.write_text('{"type":"object"}', encoding="utf-8")
    calls = []

    def fake_request(url, payload, router, poll, attempts):
        calls.append(payload)
        response = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
        headers = {"x-request-id": "inline-request", "x-inference-route": "worker",
                   "x-inference-adapter-id": checker.EXPECTED_LOCAL_ROUTER_ADAPTER_ID,
                   "x-inference-adapter-version": checker.EXPECTED_LOCAL_ROUTER_ADAPTER_VERSION,
                   "x-inference-router-input-integrity": "unchunked-v1"}
        return response, headers, json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode(), b"{}"

    monkeypatch.setattr(checker, "checker_prompt_contract_defects", lambda prompt: [])
    monkeypatch.setattr(checker, "local_http_json_with_evidence_and_retries", fake_request)
    monkeypatch.setattr(sys, "argv", ["checker", "--input", str(input_path), "--output", str(output_path),
                                    "--prompt-file", str(prompt_path), "--schema-file", str(schema_path)])
    assert checker.main() == 0
    assert len(calls) == 1


def test_checker_main_rejects_missing_router_input_attestation(monkeypatch, tmp_path):
    packet = _packet()
    input_path, prompt_path = tmp_path / "input.json", tmp_path / "prompt.md"
    schema_path, output_path = tmp_path / "schema.json", tmp_path / "output.json"
    input_path.write_text(json.dumps(packet), encoding="utf-8")
    prompt_path.write_text("local review", encoding="utf-8")
    schema_path.write_text('{"type":"object"}', encoding="utf-8")

    def fake_request(url, payload, router, poll, attempts):
        response = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
        headers = {"x-request-id": "fixture-request", "x-inference-route": "worker",
                   "x-inference-adapter-id": checker.EXPECTED_LOCAL_ROUTER_ADAPTER_ID,
                   "x-inference-adapter-version": checker.EXPECTED_LOCAL_ROUTER_ADAPTER_VERSION}
        return response, headers, json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode(), b"{}"

    monkeypatch.setattr(checker, "checker_prompt_contract_defects", lambda prompt: [])
    monkeypatch.setattr(checker, "local_http_json_with_evidence_and_retries", fake_request)
    monkeypatch.setattr(sys, "argv", ["checker", "--input", str(input_path), "--output", str(output_path),
                                    "--prompt-file", str(prompt_path), "--schema-file", str(schema_path)])
    assert checker.main() != 0


@pytest.mark.parametrize("missing_key", ["SOURCE_PAGES", "SOURCE_DELIVERY"])
def test_checker_main_rejects_partially_populated_page_before_dispatch(monkeypatch, tmp_path, missing_key):
    packet = _packet()
    packet[missing_key] = ""
    input_path, prompt_path = tmp_path / "input.json", tmp_path / "prompt.md"
    schema_path = tmp_path / "schema.json"
    input_path.write_text(json.dumps(packet), encoding="utf-8")
    prompt_path.write_text("local review", encoding="utf-8")
    schema_path.write_text('{"type":"object"}', encoding="utf-8")
    calls = []
    monkeypatch.setattr(checker, "checker_prompt_contract_defects", lambda prompt: [])
    monkeypatch.setattr(checker, "local_http_json_with_evidence_and_retries", lambda *args: calls.append(args))
    monkeypatch.setattr(sys, "argv", ["checker", "--input", str(input_path),
                                    "--prompt-file", str(prompt_path), "--schema-file", str(schema_path)])
    with pytest.raises(SystemExit, match="verified page scope"):
        checker.main()
    assert calls == []
