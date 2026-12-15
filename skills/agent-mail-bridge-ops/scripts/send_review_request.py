#!/usr/bin/env python3
"""Send a cross-system Agent Mail review request using the live identity env."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agent_mail_ops_common import (
    add_common_args,
    call_agent_mail,
    json_dump,
    load_identity,
    resolve_recipient,
)


def _read_body(args: argparse.Namespace) -> str:
    if args.body:
        return args.body
    if args.body_file:
        return Path(args.body_file).read_text(encoding="utf-8")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("Provide --body, --body-file, or stdin content")


def _message_id(payload: object) -> int | None:
    if not isinstance(payload, dict):
        return None
    deliveries = payload.get("deliveries")
    if not isinstance(deliveries, list) or not deliveries:
        return None
    first = deliveries[0]
    if not isinstance(first, dict):
        return None
    inner = first.get("payload")
    if isinstance(inner, dict) and isinstance(inner.get("id"), int):
        return inner["id"]
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    parser.add_argument("--to", default="codex@Primus", help="Recipient or alias")
    parser.add_argument("--subject", required=True, help="Message subject")
    parser.add_argument("--thread-id", required=True, help="Thread id to use for replies")
    parser.add_argument("--topic", default="cross-system", help="Agent Mail topic")
    parser.add_argument("--importance", default="high", choices=["low", "normal", "high", "urgent"])
    parser.add_argument("--ack-required", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--body", default="", help="Message body markdown")
    parser.add_argument("--body-file", default="", help="Path to message body markdown")
    parser.add_argument("--dry-run", action="store_true", help="Resolve and print payload without sending")
    parser.add_argument("--federated", action="store_true", help="Pass Name@Host recipients through unchanged")
    args = parser.parse_args()

    identity = load_identity(args.identity_env, args.platform_id)
    resolved = resolve_recipient(
        args.to,
        config_path=args.alias_config,
        federated=args.federated,
        platform_id=args.platform_id,
    )
    body_md = _read_body(args)
    send_args = {
        "project_key": identity["project_key"],
        "sender_name": identity["agent_name"],
        "sender_token": identity["registration_token"],
        "to": [resolved["recipient"]],
        "subject": args.subject,
        "body_md": body_md,
        "ack_required": args.ack_required,
        "thread_id": args.thread_id,
        "importance": args.importance,
        "topic": args.topic,
    }
    safe_payload = dict(send_args)
    safe_payload["sender_token"] = "<redacted>"
    if args.dry_run:
        json_dump({"dry_run": True, "identity_env": identity["identity_env"], "resolved": resolved, "payload": safe_payload})
        return 0

    result = call_agent_mail("send_message", send_args)
    json_dump(
        {
            "sent": True,
            "message_id": _message_id(result),
            "thread_id": args.thread_id,
            "from": identity["agent_name"],
            "platform_id": identity["platform_id"],
            "to_input": args.to,
            "to_resolved": resolved["recipient"],
            "result": result,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
