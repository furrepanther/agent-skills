#!/usr/bin/env python3
"""Reply to an existing Agent Mail message using the live identity env."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agent_mail_ops_common import add_common_args, call_agent_mail, json_dump, load_identity, resolve_recipient


def _read_body(args: argparse.Namespace) -> str:
    if args.body:
        return args.body
    if args.body_file:
        return Path(args.body_file).read_text(encoding="utf-8")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("Provide --body, --body-file, or stdin content")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    parser.add_argument("--message-id", type=int, required=True, help="Message id to reply to")
    parser.add_argument("--to", action="append", default=[], help="Optional explicit recipient; repeatable")
    parser.add_argument("--body", default="", help="Reply body markdown")
    parser.add_argument("--body-file", default="", help="Path to reply body markdown")
    args = parser.parse_args()

    identity = load_identity(args.identity_env, args.platform_id)
    payload = {
        "project_key": identity["project_key"],
        "message_id": args.message_id,
        "sender_name": identity["agent_name"],
        "sender_token": identity["registration_token"],
        "body_md": _read_body(args),
    }
    if args.to:
        payload["to"] = [
            resolve_recipient(
                recipient,
                config_path=args.alias_config,
                platform_id=args.platform_id,
            )["recipient"]
            for recipient in args.to
        ]

    result = call_agent_mail("reply_message", payload)
    json_dump(
        {
            "replied": True,
            "message_id": args.message_id,
            "from": identity["agent_name"],
            "platform_id": identity["platform_id"],
            "result": result,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
