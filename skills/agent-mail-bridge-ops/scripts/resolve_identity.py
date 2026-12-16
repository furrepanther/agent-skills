#!/usr/bin/env python3
"""Resolve an Agent Mail bridge recipient."""

from __future__ import annotations

import argparse

from agent_mail_ops_common import add_common_args, json_dump, load_identity, resolve_recipient


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    parser.add_argument("target", help="Recipient such as codex@Primus, RoseStone, or AmberGrove")
    parser.add_argument("--federated", action="store_true", help="Pass Name@Host through unchanged")
    args = parser.parse_args()

    identity = load_identity(args.identity_env, args.platform_id)
    resolved = resolve_recipient(
        args.target,
        config_path=args.alias_config,
        federated=args.federated,
        platform_id=args.platform_id,
    )
    json_dump(
        {
            "sender": identity["agent_name"],
            "platform_id": identity["platform_id"],
            "project_key": identity["project_key"],
            "identity_env": identity["identity_env"],
            "target": resolved,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
