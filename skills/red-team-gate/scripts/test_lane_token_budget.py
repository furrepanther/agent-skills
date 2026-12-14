#!/usr/bin/env python3
"""Guard the effective Red-Team Gate output-token budget against lane-config drift."""
from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
SKILL_ROOT = Path(__file__).resolve().parents[1]
RUNTIME = SKILL_ROOT / "runtime" / "primus-local-v1"
DEFAULT_CONFIG = RUNTIME / "config" / "reviewers.template.json"
TOKEN_LIMIT = 4096
CHECKER_HARD_LIMIT = 8192


def main() -> int:
    config_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CONFIG
    config = json.loads(config_path.read_text())
    active = [row for row in config.get("lanes", []) if row.get("status") == "enabled"]
    assert active, f"no enabled reviewer lanes in {config_path}"
    drifted = {row.get("id"): row.get("max_tokens") for row in active if row.get("max_tokens") != TOKEN_LIMIT}
    assert not drifted, f"enabled lanes do not match the current 4,096-token router profile: {drifted}"

    bin_dir = RUNTIME / "bin"
    sys.path.insert(0, str(bin_dir))
    sys.path.insert(0, str(RUNTIME / "lib"))
    module_path = bin_dir / "primus-general-code-review"
    loader = SourceFileLoader("primus_general_code_review_budget_test", str(module_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    assert len(active) == 9, f"expected the full 9-lane gate, found {len(active)} enabled lanes"
    required_reviewers = {"solid_snake_hidden_path_reliability", "sdlc_performance_analyst_memfab"}
    configured_reviewers = {row.get("id") for row in active}
    assert required_reviewers <= configured_reviewers, (
        f"required reliability/performance reviewers are missing: {required_reviewers-configured_reviewers}"
    )
    for lane in active:
        source = lane.get("source_agent_path")
        if source:
            profile_path = Path(source.replace("{{RUNTIME_ROOT}}", str(RUNTIME)))
            assert profile_path.is_file(), f"enabled reviewer profile is missing: {lane.get('id')} -> {profile_path}"

    checker_loader = SourceFileLoader(
        "primus_adversarial_code_checker_budget_test",
        str(bin_dir / "primus-adversarial-code-checker"),
    )
    checker_spec = importlib.util.spec_from_loader(checker_loader.name, checker_loader)
    assert checker_spec is not None
    checker = importlib.util.module_from_spec(checker_spec)
    checker_loader.exec_module(checker)
    assert checker.HARD_MAX_TOKENS == CHECKER_HARD_LIMIT
    assert checker.HARD_MAX_TOKENS >= TOKEN_LIMIT, (
        f"checker hard cap {checker.HARD_MAX_TOKENS} is below the configured lane ceiling {TOKEN_LIMIT}"
    )

    for lane in active:
        # Force the direct launcher path: inspect exact argv without writing
        # prompts, contacting inference, or launching a model.
        test_lane = {**lane, "launcher": "/bin/true"}
        for requested, expected in ((CHECKER_HARD_LIMIT, TOKEN_LIMIT), (TOKEN_LIMIT, TOKEN_LIMIT)):
            argv = module.lane_command(
                Path("/bin/true"), Path("/dev/null"), test_lane,
                Path("/tmp/input.json"), Path("/tmp/output.json"), Path("/tmp/raw.json"),
                1.0, Path("/tmp"), requested, 56000, 12000,
            )
            actual = int(argv[argv.index("--max-tokens") + 1])
            assert actual == expected, f"{lane.get('id')} emitted max-tokens={actual}, expected {expected}"

    print(
        f"lane-token-budget: PASS ({len(active)} enabled lanes at {TOKEN_LIMIT}; "
        f"checker hard cap {CHECKER_HARD_LIMIT}; child argv clamps correctly)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
