"""Keep the staged Red-Team Gate bundle hashes aligned with its source files."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = SKILL_ROOT / "runtime" / "primus-local-v1"


def test_runtime_bundle_manifest_matches_staged_file_bytes():
    manifest = json.loads((RUNTIME_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    entries = manifest.get("bundle_files")
    assert isinstance(entries, list) and entries, "runtime manifest must enumerate packaged files"

    for entry in entries:
        relative = Path(entry["path"])
        assert not relative.is_absolute() and ".." not in relative.parts, entry["path"]
        path = RUNTIME_ROOT / relative
        data = path.read_bytes()
        assert len(data) == entry["bytes"], f"{entry['path']} byte count drifted"
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], f"{entry['path']} digest drifted"


def test_runtime_common_mcp_lookup_has_no_uppercase_home_fallback():
    wrapper = (RUNTIME_ROOT / "bin" / "primus-general-code-review").read_text(encoding="utf-8")
    assert "/home/Antigravity/" not in wrapper
    assert "/mnt/f/Production/antigravity/lib/scripts/lib" in wrapper
