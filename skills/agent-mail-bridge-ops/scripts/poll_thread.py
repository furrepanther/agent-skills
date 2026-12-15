#!/usr/bin/env python3
"""Poll Agent Mail for replies on a thread or topic."""

from __future__ import annotations

import argparse
from typing import Any

from agent_mail_ops_common import add_common_args, call_agent_mail, json_dump, load_identity


def _filter_messages(messages: Any, thread_id: str) -> list[dict[str, Any]]:
    if not isinstance(messages, list):
        return []
    filtered: list[dict[str, Any]] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        if thread_id and item.get("thread_id") != thread_id:
            continue
        filtered.append(item)
    return filtered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    parser.add_argument("--thread-id", default="", help="Thread id to filter")
    parser.add_argument("--topic", default="cross-system", help="Agent Mail topic")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--include-bodies", action="store_true")
    args = parser.parse_args()

    identity = load_identity(args.identity_env, args.platform_id)
    messages = call_agent_mail(
        "fetch_inbox",
        {
            "project_key": identity["project_key"],
            "agent_name": identity["agent_name"],
            "registration_token": identity["registration_token"],
            "limit": args.limit,
            "include_bodies": args.include_bodies,
            "topic": args.topic,
        },
    )
    filtered = _filter_messages(messages, args.thread_id)
    json_dump(
        {
            "agent": identity["agent_name"],
            "platform_id": identity["platform_id"],
            "thread_id": args.thread_id,
            "topic": args.topic,
            "count": len(filtered),
            "messages": filtered,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
