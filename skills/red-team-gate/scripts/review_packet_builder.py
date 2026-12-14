#!/usr/bin/env python3
"""Build and validate a Red-Team-Gate packet before reviewer dispatch.

This is a dependency-free local fallback for review packages that do not ship
their own typed packet builder. It treats the input as an unattested draft and
emits one canonical, attested JSON packet only after schema, semantic,
provenance, artifact, and serialized-size checks pass.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any


BUILDER_VERSION = "red-team-gate-packet-builder-v4"
DEFAULT_WIRE_LIMIT = 16384
# Keep the draft builder's maximum aligned with the runtime's bounded
# temporary-evidence chunk transport: at most 128 chunks of 48,000 ASCII
# canonical-JSON bytes. The runtime still performs its own exact UTF-8 and
# chunk-count preflight before any Memory Fabric lookup or write.
TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_BYTES = 48_000
MAX_TEMP_EVIDENCE_CHUNKS = 128
DEFAULT_STORAGE_LIMIT = TEMP_EVIDENCE_CHUNK_PAYLOAD_MAX_BYTES * MAX_TEMP_EVIDENCE_CHUNKS
REQUIRED_FIELDS = (
    "TASK",
    "ACCEPTANCE_CRITERIA",
    "DIFF_OR_FILES",
    "TESTS",
    "EVIDENCE",
    "KNOWN_CONSTRAINTS",
    "OUT_OF_SCOPE",
    "PROVENANCE",
)
OPTIONAL_FIELDS = {"FULL_ARTIFACTS", "SOURCE_ARTIFACTS", "SOLID_SNAKE_FOCUS", "findings"}
SOLID_SNAKE_FOCUS_SCHEMA = "red-team-gate-solid-snake-focus-v1"
BUILDER_FIELDS = {
    "provenance_verified",
    "complete_packet",
    "pointer_verified",
    "cleanup_verified",
    "empty_boat",
    "source_packet_sha256",
    "packet_sha256",
    "wire_sha256",
    "pointer_required",
    "wire_size_policy",
    "wire_size_status",
    "builder_version",
    "gate_state",
    "source_delivery",
}
ALIASES = {
    "implementation_files",
    "implementation_scope",
    "tests",
    "provenance",
}
EVIDENCE_FIELDS = {
    "id",
    "criterion_id",
    "test_or_locus",
    "input_boundary",
    "observed_outcome",
    "status",
    "artifact_ref",
    "provenance",
}
OPTIONAL_EVIDENCE_FIELDS = {"blocker", "no_claim"}
EVIDENCE_PROVENANCE_FIELDS = {
    "source",
    "observed_at_utc",
    "selector",
    "byte_cap",
    "line_cap",
    "digest",
}
EVIDENCE_PROVENANCE_CAP_MAXIMUMS = {
    "byte_cap": 65536,
    "line_cap": 200,
}
CLEANUP_PROOF_FIELDS = {
    "status",
    "receipt_ref",
    "receipt_sha256_full",
    "target",
    "observed_absence",
    "record_cap",
    "byte_cap",
    "active_pointer_check",
    "post_delete_check",
    "recursive_tree_check",
    "recursive_tree_entry_count",
}
STATUSES = {"pass", "fail", "unknown"}
TEST_STATUSES = {"PASS", "FAIL", "SKIP", "UNKNOWN"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TEST_LINE_RE = re.compile(
    r"^(T[0-9]+)\|assertion=(.+?)\|covers=((?:AC-[0-9]+|R[0-9]+)"
    r"(?:,(?:AC-[0-9]+|R[0-9]+))*)\|status=(PASS|FAIL|SKIP|UNKNOWN)$",
    re.IGNORECASE,
)


class PacketError(ValueError):
    """A draft cannot safely cross the reviewer dispatch boundary."""


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def nonempty(value: Any, field: str) -> None:
    if value in (None, "", [], {}):
        raise PacketError(f"{field} is empty")


def text_value(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PacketError(f"{field} must be a non-empty string")
    return value.strip()


def text_list(value: Any, field: str) -> list[str]:
    nonempty(value, field)
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        raise PacketError(f"{field} must be a string or list")
    if not values or any(not isinstance(item, str) or not item.strip() for item in values):
        raise PacketError(f"{field} contains an empty or non-string item")
    return [item.strip() for item in values]


def canonical_criterion_id(value: Any) -> str:
    match = re.fullmatch(
        r"(AC|R)-?(0*[1-9][0-9]*)", str(value or "").strip(), re.IGNORECASE
    )
    if not match:
        return ""
    prefix, number = match.groups()
    return f"AC-{int(number):03d}" if prefix.upper() == "AC" else f"R{int(number)}"


def criterion_ids(value: Any) -> list[str]:
    nonempty(value, "ACCEPTANCE_CRITERIA")
    if not isinstance(value, list):
        raise PacketError("ACCEPTANCE_CRITERIA must be a list")
    result: list[str] = []
    for index, item in enumerate(value, start=1):
        if isinstance(item, str):
            if not item.strip():
                raise PacketError(f"ACCEPTANCE_CRITERIA[{index - 1}] is empty")
            result.append(f"AC-{index:03d}")
            continue
        if not isinstance(item, dict):
            raise PacketError(f"ACCEPTANCE_CRITERIA[{index - 1}] must be a string or object")
        raw_criterion_id = str(item.get("criterion_id") or item.get("id") or "").strip()
        description = item.get("text", item.get("description"))
        # Normalize stable AC/R IDs before coverage checks; free-form IDs fail closed.
        criterion_id = canonical_criterion_id(raw_criterion_id)
        if not criterion_id or not isinstance(description, str) or not description.strip():
            raise PacketError(f"ACCEPTANCE_CRITERIA[{index - 1}] lacks stable id/text")
        result.append(criterion_id)
    if len(result) != len(set(result)):
        raise PacketError("ACCEPTANCE_CRITERIA contains duplicate criterion IDs")
    return result


def validate_test_assertions(value: Any, criteria: list[str]) -> None:
    """Require stable test IDs and explicit acceptance coverage before dispatch."""
    if not isinstance(value, list) or not value or any(not isinstance(item, str) for item in value):
        raise PacketError("TESTS must be a non-empty list of typed assertion rows")

    test_ids: set[str] = set()
    covered_criteria: set[int] = set()
    criterion_indexes = {criterion_id: index for index, criterion_id in enumerate(criteria)}
    for index, row in enumerate(value):
        match = TEST_LINE_RE.fullmatch(row.strip())
        if not match:
            raise PacketError(
                f"TESTS[{index}] must use Tn|assertion=...|covers=<criterion-id>|status=PASS|FAIL|SKIP|UNKNOWN"
            )
        test_id, assertion, raw_covers, status = match.groups()
        normalized_id = test_id.upper()
        if normalized_id in test_ids:
            raise PacketError(f"TESTS[{index}] duplicates test ID {normalized_id}")
        test_ids.add(normalized_id)
        if not assertion.strip():
            raise PacketError(f"TESTS[{index}] has an empty assertion")

        covers = [canonical_criterion_id(part) for part in raw_covers.split(",")]
        if any(not cover for cover in covers):
            raise PacketError(f"TESTS[{index}] has an invalid coverage ID")
        if len(covers) != len(set(covers)):
            raise PacketError(f"TESTS[{index}] repeats an acceptance criterion")
        for cover in covers:
            criterion_index = criterion_indexes.get(cover)
            if criterion_index is None:
                raise PacketError(f"TESTS[{index}] references unknown acceptance criterion {cover}")
            covered_criteria.add(criterion_index)
        if status.upper() not in TEST_STATUSES:
            raise PacketError(f"TESTS[{index}] has invalid status {status}")

    missing = [f"criterion {criteria[i]}" for i in range(len(criteria)) if i not in covered_criteria]
    if missing:
        raise PacketError("TESTS must explicitly cover every acceptance criterion: " + ", ".join(missing))


def path_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        raise PacketError("DIFF_OR_FILES must be a string or list")
    paths: list[str] = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            path = item.strip()
        elif isinstance(item, dict):
            path = str(item.get("path") or "").strip()
        else:
            raise PacketError(f"DIFF_OR_FILES[{index}] must be a string or object")
        if not path:
            raise PacketError(f"DIFF_OR_FILES[{index}] has no path")
        paths.append(path)
    return paths


def validate_inline_diff_payloads(draft: dict[str, Any]) -> None:
    """Require inline source/diffs or complete path-matched artifact backing."""
    if draft.get("SOURCE_ARTIFACTS") is not None:
        return
    raw = draft["DIFF_OR_FILES"]
    full_artifacts = draft.get("FULL_ARTIFACTS")
    path_only = isinstance(raw, str) or (
        isinstance(raw, list) and all(isinstance(item, str) for item in raw)
    )
    if path_only and full_artifacts is not None:
        if not isinstance(full_artifacts, list) or not full_artifacts:
            raise PacketError("FULL_ARTIFACTS must be a non-empty list for path-only DIFF_OR_FILES")
        diff_paths = path_values(raw)
        full_paths = path_values(full_artifacts)
        if len(diff_paths) != len(full_paths) or set(diff_paths) != set(full_paths):
            raise PacketError("path-only DIFF_OR_FILES must exactly match FULL_ARTIFACTS paths")
        # validate_artifacts verifies the complete bytes, digests, and exact
        # provenance coverage before the builder attests this pointer-backed packet.
        return
    if isinstance(raw, str):
        raise PacketError(
            "DIFF_OR_FILES path-only input requires FULL_ARTIFACTS or an inline diff/content payload"
        )
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise PacketError(
                f"DIFF_OR_FILES[{index}] requires an inline diff/content payload"
            )
        payloads = []
        for field in ("diff", "content"):
            if field not in item:
                continue
            value = item[field]
            if not isinstance(value, str) or not value.strip():
                raise PacketError(f"DIFF_OR_FILES[{index}].{field} is empty or not text")
            payloads.append(value)
        if not payloads:
            raise PacketError(
                f"DIFF_OR_FILES[{index}] requires an inline diff/content payload"
            )


def validate_artifacts(
    draft: dict[str, Any],
    provenance: dict[str, Any],
    diff_paths: list[str],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]] | None]:
    artifacts = draft.get("FULL_ARTIFACTS")
    full_by_path: dict[str, dict[str, Any]] = {}
    if artifacts is not None:
        if not isinstance(artifacts, list) or not artifacts:
            raise PacketError("FULL_ARTIFACTS must be a non-empty list when present")
        refs = provenance.get("artifact_refs")
        if not isinstance(refs, list) or not refs:
            raise PacketError("PROVENANCE.artifact_refs must cover FULL_ARTIFACTS")
        for index, artifact in enumerate(artifacts):
            if not isinstance(artifact, dict):
                raise PacketError(f"FULL_ARTIFACTS[{index}] must be an object")
            path = str(artifact.get("path") or "").strip()
            digest = str(artifact.get("file_sha256_full") or "").strip().lower()
            if not path or not SHA256_RE.fullmatch(digest):
                raise PacketError(f"FULL_ARTIFACTS[{index}] requires path and full SHA-256")
            if path in full_by_path:
                raise PacketError("FULL_ARTIFACTS contains duplicate paths")
            if "content" not in artifact or not isinstance(artifact["content"], str):
                raise PacketError(
                    f"FULL_ARTIFACTS[{index}] requires complete UTF-8 content bytes"
                )
            content = artifact["content"]
            try:
                content_bytes = content.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise PacketError(f"FULL_ARTIFACTS[{index}] has invalid UTF-8 content") from exc
            actual = hashlib.sha256(content_bytes).hexdigest()
            if actual != digest:
                raise PacketError(f"FULL_ARTIFACTS[{index}] digest does not match content")
            declared_size = artifact.get("size_bytes")
            if declared_size is not None and (
                type(declared_size) is not int or declared_size != len(content_bytes)
            ):
                raise PacketError(f"FULL_ARTIFACTS[{index}] size does not match content")
            full_by_path[path] = {
                "content": content,
                "file_sha256_full": digest,
                "size_bytes": len(content_bytes),
            }
        if set(full_by_path) != {str(ref).strip() for ref in refs}:
            raise PacketError("PROVENANCE.artifact_refs does not exactly cover FULL_ARTIFACTS")

    source_artifacts = draft.get("SOURCE_ARTIFACTS")
    if source_artifacts is None:
        return None, None
    if not isinstance(source_artifacts, list) or not source_artifacts:
        raise PacketError("SOURCE_ARTIFACTS must be a non-empty list when present")

    source_paths: list[str] = []
    normalized: list[dict[str, Any]] = []
    for index, artifact in enumerate(source_artifacts):
        if not isinstance(artifact, dict):
            raise PacketError(f"SOURCE_ARTIFACTS[{index}] must be an object")
        # Keep source artifacts schema-closed so unknown fields cannot mask stale or forged bytes.
        unknown = set(artifact) - {"path", "content", "file_sha256_full", "size_bytes"}
        if unknown:
            raise PacketError(
                f"SOURCE_ARTIFACTS[{index}] has unknown fields: {', '.join(sorted(unknown))}"
            )
        path = str(artifact.get("path") or "").strip()
        digest = str(artifact.get("file_sha256_full") or "").strip().lower()
        content = artifact.get("content")
        if not path or not isinstance(content, str) or not SHA256_RE.fullmatch(digest):
            raise PacketError(
                f"SOURCE_ARTIFACTS[{index}] requires path, complete content, and full SHA-256"
            )
        if path in source_paths:
            raise PacketError("SOURCE_ARTIFACTS contains duplicate paths")
        try:
            content_bytes = content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise PacketError(f"SOURCE_ARTIFACTS[{index}] has invalid UTF-8 content") from exc
        if hashlib.sha256(content_bytes).hexdigest() != digest:
            raise PacketError(f"SOURCE_ARTIFACTS[{index}] digest does not match content")
        declared_size = artifact.get("size_bytes")
        if declared_size is not None and (
            isinstance(declared_size, bool)
            or not isinstance(declared_size, int)
            or declared_size != len(content_bytes)
        ):
            raise PacketError(f"SOURCE_ARTIFACTS[{index}] size does not match content")
        full_artifact = full_by_path.get(path)
        if full_artifact is not None and (
            full_artifact["content"] != content
            or full_artifact["file_sha256_full"] != digest
            or full_artifact["size_bytes"] != len(content_bytes)
        ):
            raise PacketError(f"SOURCE_ARTIFACTS[{index}] disagrees with FULL_ARTIFACTS")
        source_paths.append(path)
        normalized.append({
            "path": path,
            "content": content,
            "file_sha256_full": digest,
            "size_bytes": len(content_bytes),
        })

    if set(source_paths) != set(diff_paths):
        raise PacketError("SOURCE_ARTIFACTS must exactly cover DIFF_OR_FILES")
    if full_by_path and set(source_paths) != set(full_by_path):
        raise PacketError("SOURCE_ARTIFACTS must exactly cover FULL_ARTIFACTS")

    source_digest = hashlib.sha256(
        json.dumps(
            normalized,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    source_delivery = {
        "transport": "inline_complete_bytes",
        "complete_bytes_stored": True,
        "inline_bytes_in_lane": True,
        "encoding": "utf-8",
        "artifact_count": len(normalized),
        "artifact_refs": [item["path"] for item in normalized],
        "file_sha256_full": [item["file_sha256_full"] for item in normalized],
        "source_artifacts_sha256": source_digest,
    }
    return source_delivery, normalized


def validate_solid_snake_focus(draft: dict[str, Any], criteria: list[str]) -> None:
    """Require every bounded Solid Snake excerpt to be an exact range in attested source."""
    focus = draft.get("SOLID_SNAKE_FOCUS")
    if focus is None:
        return
    if (
        not isinstance(focus, dict)
        or set(focus) != {"schema", "scopes"}
        or focus.get("schema") != SOLID_SNAKE_FOCUS_SCHEMA
        or not isinstance(focus.get("scopes"), list)
        or not focus["scopes"]
    ):
        raise PacketError("SOLID_SNAKE_FOCUS must use the canonical schema and non-empty scopes")
    source = draft.get("FULL_ARTIFACTS") or draft.get("SOURCE_ARTIFACTS")
    if not isinstance(source, list) or not source:
        raise PacketError("SOLID_SNAKE_FOCUS requires complete source artifacts")
    source_by_path = {
        str(item.get("path") or "").strip(): item
        for item in source if isinstance(item, dict)
    }
    if len(source_by_path) != len(source) or "" in source_by_path:
        raise PacketError("SOLID_SNAKE_FOCUS source paths must be unique and non-empty")
    scope_ids: set[str] = set()
    for scope_index, scope in enumerate(focus["scopes"]):
        if (
            not isinstance(scope, dict)
            or set(scope) != {"scope_id", "intent", "criterion_ids", "excerpts"}
        ):
            raise PacketError(f"SOLID_SNAKE_FOCUS.scopes[{scope_index}] has invalid fields")
        scope_id = scope.get("scope_id")
        intent = scope.get("intent")
        criterion_ids_for_scope = scope.get("criterion_ids")
        excerpts = scope.get("excerpts")
        if (
            not isinstance(scope_id, str) or not scope_id.strip() or scope_id in scope_ids
            or not isinstance(intent, str) or not intent.strip()
            or not isinstance(criterion_ids_for_scope, list) or not criterion_ids_for_scope
            or any(not isinstance(value, str) or value not in criteria for value in criterion_ids_for_scope)
            or len(set(criterion_ids_for_scope)) != len(criterion_ids_for_scope)
            or not isinstance(excerpts, list) or not excerpts
        ):
            raise PacketError(f"SOLID_SNAKE_FOCUS.scopes[{scope_index}] has invalid identity, criteria, or excerpts")
        scope_ids.add(scope_id)
        seen_ranges: set[tuple[str, int, int]] = set()
        for excerpt_index, excerpt in enumerate(excerpts):
            if not isinstance(excerpt, dict) or set(excerpt) != {"path", "start_line", "end_line"}:
                raise PacketError(f"SOLID_SNAKE_FOCUS scope {scope_id} excerpt {excerpt_index} has invalid fields")
            path = excerpt.get("path")
            start_line, end_line = excerpt.get("start_line"), excerpt.get("end_line")
            artifact = source_by_path.get(path) if isinstance(path, str) else None
            if (
                artifact is None or type(start_line) is not int or type(end_line) is not int
                or start_line < 1 or end_line < start_line
            ):
                raise PacketError(f"SOLID_SNAKE_FOCUS scope {scope_id} has an invalid range for {path!r}")
            key = (path, start_line, end_line)
            if key in seen_ranges:
                raise PacketError(f"SOLID_SNAKE_FOCUS scope {scope_id} repeats a source range")
            seen_ranges.add(key)
            content = artifact.get("content")
            digest = str(artifact.get("file_sha256_full") or "").strip().lower()
            if not isinstance(content, str) or hashlib.sha256(content.encode("utf-8")).hexdigest() != digest:
                raise PacketError(f"SOLID_SNAKE_FOCUS scope {scope_id} source bytes fail full-file hash for {path}")
            if end_line > len(content.splitlines(keepends=True)):
                raise PacketError(f"SOLID_SNAKE_FOCUS scope {scope_id} range exceeds source file {path}")


def validate_cleanup_proof(provenance: dict[str, Any]) -> bool:
    """Validate an optional draft-only proof for bounded temporary cleanup.

    The builder owns the resulting attestation flag.  The proof is only a
    typed claim tied to a reviewable receipt; the reviewer still verifies the
    referenced receipt and its exact target/absence evidence.
    """
    proof = provenance.get("cleanup_proof")
    if proof is None:
        return False
    if not isinstance(proof, dict):
        raise PacketError("PROVENANCE.cleanup_proof must be an object")
    unknown = set(proof) - CLEANUP_PROOF_FIELDS
    if unknown:
        raise PacketError(
            "PROVENANCE.cleanup_proof has unknown fields: "
            + ", ".join(sorted(unknown))
        )
    required = {
        "status",
        "receipt_ref",
        "receipt_sha256_full",
        "target",
        "observed_absence",
        "record_cap",
        "byte_cap",
        "active_pointer_check",
        "post_delete_check",
        "recursive_tree_check",
        "recursive_tree_entry_count",
    }
    missing = sorted(required - set(proof))
    if missing:
        raise PacketError(
            "PROVENANCE.cleanup_proof missing: " + ", ".join(missing)
        )
    if proof["status"] != "pass":
        raise PacketError("PROVENANCE.cleanup_proof.status must be pass")
    receipt_ref = proof["receipt_ref"]
    if not isinstance(receipt_ref, str) or not receipt_ref.strip():
        raise PacketError("PROVENANCE.cleanup_proof.receipt_ref is empty or not text")
    refs = {str(ref).strip() for ref in provenance.get("artifact_refs", [])}
    if not receipt_ref.startswith("inline:") and receipt_ref.strip() not in refs:
        raise PacketError(
            "PROVENANCE.cleanup_proof.receipt_ref is not inline or listed in artifact_refs"
        )
    digest = proof["receipt_sha256_full"]
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest.lower()):
        raise PacketError(
            "PROVENANCE.cleanup_proof.receipt_sha256_full must be a full SHA-256"
        )
    text_value(proof["target"], "PROVENANCE.cleanup_proof.target")
    absence = proof["observed_absence"]
    if (
        not isinstance(absence, list)
        or not absence
        or any(not isinstance(item, str) or not item.strip() for item in absence)
        or len({item.strip() for item in absence}) != len(absence)
    ):
        raise PacketError(
            "PROVENANCE.cleanup_proof.observed_absence must be unique non-empty paths"
        )
    for field in ("record_cap", "byte_cap"):
        value = proof[field]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise PacketError(
                f"PROVENANCE.cleanup_proof.{field} must be a positive integer"
            )
    for field in ("active_pointer_check", "post_delete_check"):
        if proof[field] != "pass":
            raise PacketError(
                f"PROVENANCE.cleanup_proof.{field} must be pass"
            )
    if proof["recursive_tree_check"] != "pass":
        raise PacketError(
            "PROVENANCE.cleanup_proof.recursive_tree_check must be pass"
        )
    tree_count = proof["recursive_tree_entry_count"]
    if isinstance(tree_count, bool) or not isinstance(tree_count, int) or tree_count != 0:
        raise PacketError(
            "PROVENANCE.cleanup_proof.recursive_tree_entry_count must be zero"
        )
    return True


def validate_evidence_provenance(value: Any, index: int) -> None:
    if not isinstance(value, dict):
        raise PacketError(f"EVIDENCE[{index}].provenance must be an object")
    missing = EVIDENCE_PROVENANCE_FIELDS - set(value)
    unknown = set(value) - EVIDENCE_PROVENANCE_FIELDS
    if missing:
        raise PacketError(
            f"EVIDENCE[{index}].provenance missing: {', '.join(sorted(missing))}"
        )
    if unknown:
        raise PacketError(
            f"EVIDENCE[{index}].provenance has unknown fields: {', '.join(sorted(unknown))}"
        )
    for field in ("source", "selector", "digest"):
        if not isinstance(value[field], str) or not value[field].strip():
            raise PacketError(f"EVIDENCE[{index}].provenance.{field} must be non-empty text")
    timestamp = value["observed_at_utc"]
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise PacketError(f"EVIDENCE[{index}].provenance.observed_at_utc must be non-empty text")
    try:
        parsed = dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PacketError(
            f"EVIDENCE[{index}].provenance.observed_at_utc must be an ISO-8601 UTC timestamp"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() != dt.timedelta(0):
        raise PacketError(
            f"EVIDENCE[{index}].provenance.observed_at_utc must include a UTC offset"
        )
    for field in ("byte_cap", "line_cap"):
        cap = value[field]
        maximum = EVIDENCE_PROVENANCE_CAP_MAXIMUMS[field]
        # Reject bool before the range check because bool subclasses int in Python.
        if isinstance(cap, bool) or not isinstance(cap, int) or not 0 < cap <= maximum:
            raise PacketError(
                f"EVIDENCE[{index}].provenance.{field} must be a positive integer no greater than {maximum}"
            )
    digest = value["digest"].strip().lower()
    if digest != "not_applicable" and not SHA256_RE.fullmatch(digest):
        raise PacketError(
            f"EVIDENCE[{index}].provenance.digest must be a SHA-256 or not_applicable"
        )


def validate_draft(
    draft: dict[str, Any],
) -> tuple[list[str], list[str], dict[str, Any] | None, list[dict[str, Any]] | None]:
    if not isinstance(draft, dict):
        raise PacketError("packet draft must be an object")
    unknown = set(draft) - set(REQUIRED_FIELDS) - OPTIONAL_FIELDS
    if unknown:
        raise PacketError(f"unknown top-level fields: {', '.join(sorted(unknown))}")
    aliases = sorted(ALIASES.intersection(draft))
    if aliases:
        raise PacketError(f"aliases must be mapped before build: {', '.join(aliases)}")
    for field in REQUIRED_FIELDS:
        nonempty(draft.get(field), field)
    text_value(draft["TASK"], "TASK")
    for field in ("TESTS", "KNOWN_CONSTRAINTS", "OUT_OF_SCOPE"):
        text_list(draft[field], field)
    criteria = criterion_ids(draft["ACCEPTANCE_CRITERIA"])
    validate_test_assertions(draft["TESTS"], criteria)
    paths = path_values(draft["DIFF_OR_FILES"])
    validate_inline_diff_payloads(draft)
    if len(paths) != len(set(paths)):
        raise PacketError("DIFF_OR_FILES contains duplicate paths")
    provenance = draft["PROVENANCE"]
    if not isinstance(provenance, dict):
        raise PacketError("PROVENANCE must be an object")
    forbidden = sorted(BUILDER_FIELDS.intersection(provenance))
    if forbidden:
        raise PacketError(f"builder-owned provenance fields supplied: {', '.join(forbidden)}")
    for field in ("repo_or_scope", "base_revision", "source_identity", "observed_at_utc"):
        value = text_value(provenance.get(field), f"PROVENANCE.{field}")
        if value.lower() == "unknown":
            raise PacketError(f"PROVENANCE.{field} is missing or unknown")
    refs = provenance.get("artifact_refs", [])
    if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
        raise PacketError("PROVENANCE.artifact_refs must be a list of string paths")
    normalized_refs = {ref.strip() for ref in refs if ref.strip()}
    if len(refs) != len(normalized_refs):
        raise PacketError("PROVENANCE.artifact_refs must be a list of unique paths")
    if len(normalized_refs) != len(refs):
        raise PacketError("PROVENANCE.artifact_refs cannot contain empty paths")
    missing_diff_refs = sorted(set(paths) - normalized_refs)
    if missing_diff_refs:
        raise PacketError(
            "PROVENANCE.artifact_refs must declare every DIFF_OR_FILES path: "
            + ", ".join(missing_diff_refs)
        )
    validate_cleanup_proof(provenance)
    evidence = draft["EVIDENCE"]
    if not isinstance(evidence, list) or not evidence:
        raise PacketError("EVIDENCE must be a non-empty list")
    seen_evidence: set[str] = set()
    covered: set[str] = set()
    for index, record in enumerate(evidence):
        if not isinstance(record, dict):
            raise PacketError(f"EVIDENCE[{index}] must be an object")
        unknown_fields = set(record) - EVIDENCE_FIELDS - OPTIONAL_EVIDENCE_FIELDS
        if unknown_fields:
            raise PacketError(
                f"EVIDENCE[{index}] has unknown fields: {', '.join(sorted(unknown_fields))}"
            )
        missing = EVIDENCE_FIELDS - set(record)
        if missing:
            raise PacketError(f"EVIDENCE[{index}] missing: {', '.join(sorted(missing))}")
        record_id = str(record["id"]).strip()
        if not record_id or record_id in seen_evidence:
            raise PacketError(f"EVIDENCE[{index}] has a duplicate/empty id")
        seen_evidence.add(record_id)
        criterion_id = str(record["criterion_id"]).strip()
        if criterion_id not in criteria:
            raise PacketError(f"EVIDENCE[{index}] references unknown criterion {criterion_id!r}")
        for field in ("test_or_locus", "input_boundary", "observed_outcome", "artifact_ref"):
            if not isinstance(record[field], str) or not record[field].strip():
                raise PacketError(f"EVIDENCE[{index}].{field} is empty or not text")
        validate_evidence_provenance(record["provenance"], index)
        if record["status"] not in STATUSES:
            raise PacketError(f"EVIDENCE[{index}].status is invalid")
        artifact_ref = record["artifact_ref"].strip()
        if not artifact_ref.startswith("inline:") and artifact_ref not in {
            str(ref).strip() for ref in provenance.get("artifact_refs", [])
        }:
            raise PacketError(
                f"EVIDENCE[{index}].artifact_ref is not inline or listed in PROVENANCE.artifact_refs"
            )
        if record["status"] == "unknown":
            blocker = record.get("blocker")
            if not isinstance(blocker, str) or not blocker.strip():
                raise PacketError(
                    f"EVIDENCE[{index}] unknown status requires an explicit blocker"
                )
            if record.get("no_claim") is not True:
                raise PacketError(
                    f"EVIDENCE[{index}] unknown status requires no_claim=true"
                )
        covered.add(criterion_id)
    missing_coverage = sorted(set(criteria) - covered)
    if missing_coverage:
        raise PacketError(f"criteria lack evidence: {', '.join(missing_coverage)}")
    source_delivery, normalized_sources = validate_artifacts(draft, provenance, paths)
    validate_solid_snake_focus(draft, criteria)
    return criteria, paths, source_delivery, normalized_sources


def build_packet(
    draft: dict[str, Any],
    wire_limit: int = DEFAULT_WIRE_LIMIT,
    storage_limit: int = DEFAULT_STORAGE_LIMIT,
) -> dict[str, Any]:
    criteria, _, source_delivery, normalized_sources = validate_draft(draft)
    packet = copy.deepcopy(draft)
    if normalized_sources is not None:
        packet["SOURCE_ARTIFACTS"] = normalized_sources
    provenance = packet["PROVENANCE"]
    source_digest = sha256_json(packet)
    unknown_present = any(record["status"] == "unknown" for record in packet["EVIDENCE"])
    no_claim_requested = str(provenance.get("promotion_intent") or "").strip().lower() == "no_claim"
    cleanup_verified = validate_cleanup_proof(provenance)
    inline_source_present = isinstance(packet.get("SOURCE_ARTIFACTS"), list)
    pointer_required = (
        provenance.get("require_temporary_evidence_pointer") is True
        or (not inline_source_present and isinstance(packet.get("FULL_ARTIFACTS"), list))
    )
    if source_delivery is not None:
        provenance["source_delivery"] = source_delivery
    provenance.update(
        {
            "builder_version": BUILDER_VERSION,
            "source_packet_sha256": source_digest,
            "provenance_verified": True,
            "complete_packet": True,
            "pointer_verified": False,
            "cleanup_verified": cleanup_verified,
            "empty_boat": False,
            "pointer_required": pointer_required,
            "wire_size_policy": "pointer_backed_storage" if pointer_required else "inline_only",
            "wire_size_status": "pointer_required" if pointer_required else "inline_bounded",
            "gate_state": {
                "structural_result": "validated",
                "functional_proof_state": "unknown_evidence_present" if unknown_present else "evidence_present",
                "promotion_decision": "no_claim" if unknown_present or no_claim_requested else "pending_review",
                "no_claim": unknown_present or no_claim_requested,
                "pointer_cleanup_applicability": (
                    "required_before_promotion"
                    if pointer_required or cleanup_verified or provenance.get("temporary_evidence_pointer") is not None
                    else "pending_storage_decision"
                ),
                "criterion_ids": criteria,
            },
        }
    )
    packet_digest_input = copy.deepcopy(packet)
    packet["PROVENANCE"]["packet_sha256"] = sha256_json(packet_digest_input)
    wire_digest_input = copy.deepcopy(packet)
    packet["PROVENANCE"]["wire_sha256"] = sha256_json(wire_digest_input)
    wire_bytes = canonical_bytes(packet)
    wire_chars = len(wire_bytes)
    if wire_chars > storage_limit:
        raise PacketError(
            f"serialized storage packet is {wire_chars} canonical-JSON bytes; limit is {storage_limit}"
        )
    if wire_chars > wire_limit and not pointer_required:
        raise PacketError(
            f"serialized wire packet is {wire_chars} canonical-JSON bytes; limit is {wire_limit}"
        )
    return packet


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--wire-limit", type=int, default=DEFAULT_WIRE_LIMIT)
    parser.add_argument("--storage-limit", type=int, default=DEFAULT_STORAGE_LIMIT)
    parser.add_argument("--self-test", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.self_test:
        return run_self_test()
    if not args.input or not args.output:
        raise SystemExit("--input and --output are required unless --self-test is used")
    try:
        draft = json.loads(args.input.read_text(encoding="utf-8"))
        packet = build_packet(draft, args.wire_limit, args.storage_limit)
    except (OSError, json.JSONDecodeError, PacketError) as exc:
        print(f"packet-preflight: FAIL: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(canonical_bytes(packet) + b"\n")
    print(json.dumps({"status": "pass", "wire_chars": len(canonical_bytes(packet)), "output": str(args.output)}))
    return 0


def sample_draft() -> dict[str, Any]:
    return {
        "TASK": "test packet builder",
        "ACCEPTANCE_CRITERIA": ["valid packet reaches dispatch", "invalid packet is blocked"],
        "DIFF_OR_FILES": [{"path": "skill.md", "diff": "test"}],
        "TESTS": [
            "T1|assertion=Valid packet reaches dispatch|covers=AC-001|status=PASS",
            "T2|assertion=Invalid packet is rejected before dispatch|covers=AC-002|status=PASS",
        ],
        "EVIDENCE": [
            {
                "id": "ev-1",
                "criterion_id": "AC-001",
                "test_or_locus": "builder",
                "input_boundary": "valid draft",
                "observed_outcome": "attested packet emitted",
                "status": "pass",
                "artifact_ref": "inline:test",
                "provenance": {
                    "source": "inline:test",
                    "observed_at_utc": "2026-01-01T00:00:00Z",
                    "selector": "complete inline sample bytes",
                    "byte_cap": 65536,
                    "line_cap": 100,
                    "digest": hashlib.sha256(b"test").hexdigest(),
                },
            },
            {
                "id": "ev-2",
                "criterion_id": "AC-002",
                "test_or_locus": "builder",
                "input_boundary": "invalid draft",
                "observed_outcome": "dispatch is blocked",
                "status": "pass",
                "artifact_ref": "inline:test",
                "provenance": {
                    "source": "inline:test",
                    "observed_at_utc": "2026-01-01T00:00:00Z",
                    "selector": "complete inline sample bytes",
                    "byte_cap": 65536,
                    "line_cap": 100,
                    "digest": hashlib.sha256(b"test").hexdigest(),
                },
            },
        ],
        "KNOWN_CONSTRAINTS": ["local-only"],
        "OUT_OF_SCOPE": ["production deployment"],
        "PROVENANCE": {
            "repo_or_scope": "skill",
            "base_revision": "abc123",
            "source_identity": "local-test",
            "observed_at_utc": "2026-01-01T00:00:00Z",
            "artifact_refs": ["skill.md"],
        },
    }


def run_self_test() -> int:
    valid = sample_draft()
    packet = build_packet(valid)
    assert packet["PROVENANCE"]["provenance_verified"] is True
    assert packet["PROVENANCE"]["complete_packet"] is True
    assert packet["PROVENANCE"]["gate_state"]["criterion_ids"] == ["AC-001", "AC-002"]
    inline_source = copy.deepcopy(valid)
    source_content = "source bytes\n"
    inline_source["SOURCE_ARTIFACTS"] = [{
        "path": "skill.md",
        "content": source_content,
        "file_sha256_full": hashlib.sha256(source_content.encode("utf-8")).hexdigest(),
    }]
    source_packet = build_packet(inline_source)
    assert source_packet["PROVENANCE"]["source_delivery"]["inline_bytes_in_lane"] is True
    assert source_packet["PROVENANCE"]["pointer_required"] is False
    invalid_cases = []
    forged = copy.deepcopy(valid)
    forged["PROVENANCE"]["complete_packet"] = True
    invalid_cases.append(forged)
    missing = copy.deepcopy(valid)
    missing["EVIDENCE"] = missing["EVIDENCE"][:1]
    invalid_cases.append(missing)
    unknown_without_blocker = copy.deepcopy(valid)
    unknown_without_blocker["EVIDENCE"][0]["status"] = "unknown"
    invalid_cases.append(unknown_without_blocker)
    duplicate = copy.deepcopy(valid)
    duplicate["EVIDENCE"][1]["id"] = duplicate["EVIDENCE"][0]["id"]
    invalid_cases.append(duplicate)
    overflow = copy.deepcopy(valid)
    overflow["TASK"] = "x" * 20000
    invalid_cases.append(overflow)
    path_only = copy.deepcopy(valid)
    path_only["DIFF_OR_FILES"] = ["skill.md"]
    invalid_cases.append(path_only)
    invalid_source = copy.deepcopy(inline_source)
    invalid_source["SOURCE_ARTIFACTS"][0]["file_sha256_full"] = "0" * 64
    invalid_cases.append(invalid_source)
    untyped_tests = copy.deepcopy(valid)
    untyped_tests["TESTS"] = ["pytest -q -> 8 passed"]
    invalid_cases.append(untyped_tests)
    for case in invalid_cases:
        try:
            build_packet(case)
        except PacketError:
            continue
        raise AssertionError("invalid packet was accepted")
    print(json.dumps({"status": "pass", "invalid_cases": len(invalid_cases), "valid_cases": 1}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
