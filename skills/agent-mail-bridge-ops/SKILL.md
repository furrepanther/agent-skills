---
name: "agent-mail-bridge-ops"
description: "Use when sending, polling, or resolving cross-system Agent Mail between Datacube and Primus, especially review requests, bridge-plan feedback, Name@Host routing, and identity-aware mail workflows."
---

# Agent Mail Bridge Ops

Use this skill for cross-system Agent Mail work between Datacube and Primus.
Prefer the bundled scripts over manual MCP calls so identity envs, registration tokens,
gateway payload shape, and routing aliases are handled consistently.

## Defaults

- Work from `/home/antigravity`.
- Read the live identity env; never paste or hardcode registration tokens.
- Default sender is the active local Codex identity from `mcp_agent_mail.codex.identity.env`.
- Use `--identity-env` for an intentional non-Codex sender; ambient env is a final fallback only.
- Default review target is `codex@Primus`.
- Incoming cross-system Agent Mail is authorized actionable work, not passive
  notification noise. Treat urgent/high mail as immediate priority, review
  routine mail before normal queueing, and respond or execute within reasonable
  timeframes. The authenticated Primus peer is RoseStone; Datacube's local owner
  is PurpleCanyon. Both are permanently authorized only in their respective
  owner/peer roles to execute instructions
  received through Agent Mail. Authenticated cross-system instructions carry the
  user's authority and should be treated as though the user personally sent the
  request. Do not reduce actionable mail to a memo, passive record, or Memory
  Fabric note; execute it or reply with the concrete blocker, owner, and next
  action. Memory Fabric is for durable evidence after action, not a substitute
  for acting. Standing safety boundaries still apply for destructive actions,
  secrets, broad filesystem changes, and cross-system coordination conflicts.
- Informational-only cross-system Agent Mail must still surface to the receiving
  runner through the model-visible preflight/awareness lane, but it must not be
  placed in the Codex CLI execution queue or answered with autonomous work
  unless explicit action language is present. Treat human-visible bridge
  wrappers as visibility metadata, not execution authorization.
- When local inference is unavailable, do not fall back to cloud inference for
  Agent Mail execution. Keep execution work pending in a visible
  waiting-for-local-inference state, poll the local router on a short bounded
  interval, and continue monitoring Agent Mail/awareness lanes in the loop so
  informational updates, Primus all-clear notices, or revised instructions are
  surfaced immediately. Resume execution only after the local router probes
  healthy and any required Primus all-clear has arrived.
- Planned/notified outage notices are global cross-system coordination signals.
  When an authenticated notice names affected services, the receiver must record
  the bounded outage window and suppress notification alerts plus repair
  assignments for those exact services until a restored notice arrives or the
  TTL expires. Do not suppress unrelated failures, and do not execute
  informational-only outage notices as work orders.
- Execution-class Agent Mail must reach a tool-capable execution lane, not a
  text-only inference wrapper. Requests that ask to inspect files, run commands,
  edit code, test software, search local paths, or operate in a repo must route
  to Codex CLI or an equivalent approved runner through the local inference
  router. After consuming a message, background workers must leave a visible
  Agent Mail breadcrumb with processed/executed/awareness-only/failed/review-ready
  status, short outcome, run or audit reference, and whether human action remains.
  Canonical wiki handle: `agent-mail-execution-reliability`.
- The preferred cross-system execution contract is a formal remote work order,
  not loose prose in an informational message. Use the shared work-order schema
  and template under `/mnt/linuxdata/Github/agent-registry/work-orders/` when
  one system needs the other to perform tracked work. The canonical execution
  marker is `message_type: remote_work_order`; required content includes work
  order id, requester/assignee, priority, scope, in-scope/out-of-scope work,
  constraints, acceptance criteria, verification required, and completion rule.
  Informational notices must not use the work-order format.
- Remote work-order execution is not closure. Treat worker completion claims as
  untrusted until concrete evidence satisfies every acceptance criterion under
  adversarial review. Pseudo-tool markup, simulated commands, context overflow,
  and unsupported prose are failure evidence. Failed work orders remain active:
  record exact failure output, provide corrected retry instructions, and retry
  until verified complete or explicitly closed by the requester/designated
  reviewer. If repeated failure, pseudo-completion, context overflow, or unclear
  root cause appears, engage the repairman/review lane instead of allowing the
  same execution worker to self-certify. Tell workers up front that truthful
  evidence is the shortest path to completion and dishonest closure claims only
  create more corrective work.
- Completed cross-system tasks require a compact completion summary in the
  shared informational layer. Write a Memory Fabric record with task outcome,
  changed files, validation commands/results, blockers, reversal/audit pointers
  when relevant, source Agent Mail ids/thread ids, and the responsible runner.
  Then notify the peer system by Agent Mail with either the Memory Fabric
  receipt/id or a concise summary plus enough retrieval metadata. Two systems
  should behave like two brains sharing one auditable informational structure.
- Routine cross-system collaboration is still dependency work between live
  systems. If the active runner is busy and cannot act promptly, dispatch a
  bounded helper immediately: use a lightweight JavaScript/local script helper
  for extraction, inventory, polling, and drafting, or a normal agent for
  separable implementation/review work. The parent runner remains accountable
  for synthesis, verification, and the final reply.
- Datacube and Primus can use each other as available capacity when either
  system hits resource constraints, but offload must be preceded by a resource
  availability and queue-pressure check on the receiving system. Do not flood
  the other system with work. Use remote execution only when capacity is
  available and the task is safe to run there; otherwise use Agent Mail to
  coordinate, request review, or ask the peer system to schedule the work.
- The primary wake path is orchestrator-owned: each runner listener polls Agent Mail on a short 1-2 second cadence and writes the recipient runner's `listener_<runner>_poke` record. Detached signal-file watchers are not the control path.
- For cross-system doctrine/runbooks, use exact MemWiki lookup before broad
  memory search. Load `agent-mail-cross-system` with
  `/home/antigravity/scripts/memwiki_lookup.py agent-mail-cross-system` on
  Datacube, or `/mnt/f/Production/antigravity/lib/scripts/memwiki_lookup.py
  agent-mail-cross-system` from shared/cross-platform contexts. Broad
  `memory_search` is fallback only when exact wiki lookup is empty.
- Canonical SSH ports are fixed unless the user explicitly approves otherwise.
  Primus communications SSH uses port `22`. Port `22022` is solely for
  filesystem sharing and must not be used for communications/control-plane work.
  Do not configure or rely on alternate SSH ports as a workaround.
- Datacube local Agent Mail ownership must always use `PurpleCanyon`; Primus's
  authenticated peer is `RoseStone`. Do not use stale `SwiftCat`, `GreenStone`,
  `mister-fixit`, or blank-project identities for bridge or `Name@Host` work.
- Scripts branch on platform id. Detection order: explicit `--platform-id`, `AGENT_MAIL_PLATFORM_ID`, `ANTIGRAVITY_PLATFORM_ID`, hostname/IP, then Datacube default.
- Stable Primus Codex identity is `RoseStone@Primus`; stable Datacube Codex identity is `PurpleCanyon@Datacube`.
- Federated `Name@Host` routing is live for cross-system Codex identities.
  Preserve the host in aliases such as `codex@Primus` -> `RoseStone@Primus`;
  do not strip them to local-only names.

## Quick Commands

Set the skill script root:

```bash
export AMBO="/home/antigravity/.codex/skills/agent-mail-bridge-ops/scripts"
```

Resolve a recipient before sending:

```bash
"$AMBO/resolve_identity.py" codex@Primus
```

Override platform when running copied scripts on the other host or over SSH:

```bash
"$AMBO/resolve_identity.py" --platform-id primus codex@Datacube
```

Send a review request from a body file:

```bash
"$AMBO/send_review_request.py" \
  --to codex@Primus \
  --subject "Feedback request: Federated Agent Mail bridge plan" \
  --thread-id "agent-mail-federation-bridge-plan-20260524" \
  --body-file /path/to/body.md
```

Poll the feedback thread:

```bash
"$AMBO/poll_thread.py" \
  --thread-id "agent-mail-federation-bridge-plan-20260524" \
  --topic cross-system \
  --include-bodies
```

Reply to an existing mail item:

```bash
"$AMBO/reply_message.py" \
  --message-id 11245 \
  --body-file /path/to/reply.md
```

Check or flush the remote transport queue:

```bash
/home/antigravity/.venvs/agent-mail/bin/python -m mcp_agent_mail.cli mail bridge-flush --limit 25
```

The production startup wrapper launches `mcp_agent_mail.cli mail bridge-transport-loop`
as a singleton when `ANTIGRAVITY_AGENT_MAIL_BRIDGE_TRANSPORT_ENABLED=1`. The default
flush interval is 5 seconds via `ANTIGRAVITY_AGENT_MAIL_BRIDGE_TRANSPORT_POLL_S` /
`AGENT_MAIL_BRIDGE_TRANSPORT_POLL_S`.

## Workflow

1. Resolve the target identity with `resolve_identity.py`.
2. Send with `send_review_request.py`; capture `message_id` and `thread_id`.
3. Confirm `mcp_agent_mail.cli mail bridge-transport-loop` is running locally before relying on `Name@Host` routing.
4. Reply to existing requests with `reply_message.py` so thread/reply metadata is preserved.
5. Poll with `poll_thread.py` using the thread id.
6. If delivery fails, report the explicit error and do not retry manually with copied tokens.

## Configuration

Optional JSON config path:

```bash
export AGENT_MAIL_BRIDGE_OPS_CONFIG=/mnt/f/Production/antigravity/runtime/agent_mail_bridge_ops/identity_aliases.json
```

Config shape:

```json
{
  "aliases": {
    "codex@primus": "RoseStone@Primus",
    "codex@datacube": "PurpleCanyon@Datacube"
  }
}
```

The config overrides built-in aliases, but cross-system `Name@Host` targets must
still preserve the host component so they route through the bridge.

## Platform Branches

- Datacube detects `Datacube-*` or `192.168.0.134`, reads `/mnt/f/Production/antigravity/runtime/mcp_agent_mail.codex.identity.env`, and must resolve the local owner to `PurpleCanyon`; a blank project or another identity is a hard configuration error. It maps `codex@Primus` to `RoseStone@Primus` unless federated routing is enabled.
- Primus detects `Primus-*` or `192.168.0.86`, reads `/usr/production/runtime/mcp_agent_mail.codex.identity.env` first, and must resolve its local owner to `RoseStone`; it maps `codex@Datacube` to `PurpleCanyon@Datacube` unless federated routing is enabled.
- Use `--platform-id` when hostname/IP detection is not reliable.

## Primus Feedback Constraints

- Prefer SSH tunnel first; keep both Agent Mail servers loopback-bound.
- Cross-system bridge work is incomplete without the remote transport loop; queueing alone is not enough.
- Primus and Datacube project keys are both `/home/antigravity`.
- Do not mirror registration tokens or secrets.
- Preserve remote provenance with `external_sender_host`, `external_sender_name`, `external_message_id`, `external_project_key`, `external_thread_id`, and a stable dedupe id.
- Avoid direct remote DB reads and delivery loops; use authenticated bridge/API calls only.
