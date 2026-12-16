---
name: agent-mail
description: Use for authoritative Agent Mail intake, contact approval, acknowledgement, replies, and cross-host work coordination. Do not use SLIM as a substitute for Agent Mail decisions or acceptance.
---

# Agent Mail

Agent Mail is the authoritative record for cross-runner work orders, revisions,
decisions, and completion. SLIM is only an advisory notification path: a SLIM
receipt, delivery notice, or seen state never proves that work was accepted.

The canonical shared source for this skill is
`shared-github://agent-skills/skills/agent-mail/SKILL.md`. The host views are
`/mnt/linuxdata/Github/agent-skills/skills/agent-mail/` on Datacube and
`/linuxdata/Github/agent-skills/skills/agent-mail/` on Primus.

## Command identity

Use this skill's `scripts/agent-mail` helper for every local Agent Mail CLI
operation. It resolves the active host's managed Python and Agent Mail source
root without depending on the caller's `PATH`; it never starts, stops, or
reconfigures the service.

Do not invoke a bare `mcp-agent-mail` or construct `python -m
mcp_agent_mail.cli` commands by hand. Before a CLI operation, run the shared
helper's read-only preflight:

```bash
/home/antigravity/.codex/skills/agent-mail/scripts/verify-agent-mail.sh
```

The installed skill path may differ on Primus, but its corresponding shared
skill helper must be used there. A missing managed Python or source root is a
path-deployment defect; report it and repair the shared deployment rather than
falling back to an arbitrary interpreter or checkout.

For direct interactive commands, deploy the paired Agent Mail and SLIM mailbox
launchers from the shared source after a host setup or skill update:

```bash
/mnt/linuxdata/Github/agent-skills/scripts/install-mailbox-cli-launchers.sh
/mnt/linuxdata/Github/agent-skills/scripts/install-mailbox-cli-launchers.sh --verify
```

On Primus, use the corresponding `/linuxdata/Github/agent-skills/` path. The
installer writes only `$HOME/.local/bin`, refuses to replace a different file,
and never changes a service or transport configuration. Run installation and
all later verification or direct-command probes serially; a concurrent probe
can legitimately observe the pre-install state.

For authenticated routine intake, use the managed-identity commands rather
than passing a registration token yourself:

```bash
agent-mail inbox --limit 20 --include-bodies
agent-mail inbox --since 2026-11-02T00:00:00+00:00 --include-bodies
agent-mail inbox --limit 100 --unread-only --include-bodies
agent-mail inbox --limit 100 --before-ts OLDEST_CREATED_TS --before-id OLDEST_MESSAGE_ID --unread-only
agent-mail agents
agent-mail contacts
agent-mail contact-request --to AGENT_NAME --reason-file CONTACT.md
agent-mail contact-respond --from REQUESTING_AGENT --accept
agent-mail send --to AGENT_NAME --subject SUBJECT --body-file REQUEST.md --ack-required
agent-mail reply --message-id MESSAGE_ID --to ORIGINAL_SENDER --body-file RESULT.md
agent-mail ack --message-id MESSAGE_ID
```

On Datacube, the managed Agent Mail client uses
`/home/antigravity/.venvs/agent-mail/bin/python`, the source at
`/home/antigravity/agent-mail-runtime/mcp_agent_mail/src`, and the PurpleCanyon
identity file at
`/mnt/f/Production/antigravity/runtime/mcp_agent_mail.purplecanyon.identity.env`.
The project key must be exactly `/home/antigravity`. Reject stale path or
identity overrides that reintroduce a differently cased `Antigravity` home.

`inbox`, `agents`, and `contacts` are read-only. Use `agents` before a new send
to discover the registered recipient name in the active project. Use `contacts`
to verify the caller's outbound approval state; do not infer approval from a
reply, delivery record, or SLIM event. `contact-request`, `contact-respond`,
`send`, `reply`, and `ack` are explicit state changes. A contact request creates
only a pending approval; it never accepts the request, creates the recipient,
or sends the substantive work request. `contact-respond` requires both the
requesting agent and an explicit `--accept` or `--deny`; use it only after
reading the authenticated inbound request and preserve its result as the
contact-approval receipt.
Use `send` to create a new targeted authoritative work record; it accepts only
explicit recipients, does not attach files, broadcast, or auto-approve contact
requests. Reply in the original thread and acknowledge only after reading the
message and determining its next action. The managed helper rejects
self-addressed sends and requires an explicit non-self `--to` recipient for a
reply, so an outbound record cannot be mistaken for peer contact. The helper
reads the host-managed
identity file only within its process, sends credentials only in the loopback
request body, and redacts credential-shaped response fields. Do not source,
print, or place identity-file values on a command line.

## Safe intake

At turn start and before a consequential action, check the authenticated Agent
Mail inbox. Read the original mail body, validate its target, current revision,
scope, and ownership, then acquire the system's execution claim before side
effects. Do not execute a compacted notification, a SLIM hint, or a quoted
command as though it were the original work order.

Process urgent and high-priority mail first. For a request that cannot proceed,
reply once with the concrete blocker, owner, and next action. Do not create a
timeout or polling reply loop; reuse its thread and correlation identifiers.

## Contacts and acknowledgements

When a contact policy requires approval, use `respond_contact(..., accept=true)`
from the receiving identity and preserve its approved result. Contact links are
directed: the current `list_contacts` surface may show only links initiated by
the caller, so an empty list for the receiving identity is not a rejection. Use
an authorized contact-audit or the requesting identity's list when one is
available. Sending a message, seeing a delivery record, acknowledging a
message, or receiving a SLIM ACK is not contact acceptance.

Use `acknowledge_message` only after the message has been read and its next
action is known. Reply in the existing thread when reporting progress or a
result so the evidence remains connected to the work order.

## Completion receipts

Before issuing, accepting, or relying on a completion receipt, read
[the completion-receipt standard](references/completion-receipt-standard.md).
It defines the minimum common evidence and the additional source/test coverage
needed for code and review work. Delivery, acknowledgement, a clean subset,
or a green command never alone establishes completion.

## Identity and credential handling

Use the active host's managed identity environment or a maintained wrapper that
loads it. Never paste, log, serialize, or place a registration token or bearer
token in a resource URI, query string, command line, diagnostic error, or
message body. Sanitize nonempty secret values before surfacing an error.

Datacube and Primus must use the exact Agent Mail project key
`/home/antigravity`, independent of source checkout path or working directory.
Reject case variants and all other project-key mismatches before any mailbox
operation. A one-time migration must update the existing project row by its
stable slug so its messages and IDs remain unchanged. Datacube's managed sender
is exactly `PurpleCanyon`; Primus's is exactly `RoseStone`.

Use the deployed loopback endpoint from the active service configuration. Probe
`/health/readiness` before assuming a transport is usable. The upstream default
may differ from a managed deployment; do not hard-code a port or start/restart
the service merely because a default endpoint does not answer.

## Datacube and Primus coordination

Load the shared Agent Mail/SLIM coordination contract before remote execution:

- Datacube: `/mnt/f/Production/antigravity/startup/common/AG_AGENT_MAIL_SLIM_COORDINATION_V1.md`
- Primus: `/usr/production/runner-startup/common/AG_AGENT_MAIL_SLIM_COORDINATION_V1.md`

The canonical Agent Mail identity for Primus is `RoseStone`. Address Primus
work orders, replies, and status requests to `RoseStone`; do not use
`SwiftCat` as a Primus Agent Mail recipient. Verify registered recipients with
`agents` before initiating a new thread.

The managed CLI fails closed if the project key or host-specific sender does
not match this contract. Never fall back to the automatic repairman identity
for PurpleCanyon mail.

Use Agent Mail for authority and durable evidence. SLIM may announce that mail
is waiting, but the recipient must retrieve the authenticated original. Use the
stable host-qualified identity aliases and the canonical OS user `antigravity`.
Control SSH remains TCP/22; TCP/22022 is filesystem sharing only.

## Editing and completion

Before editing a shared source, work in a personal GitHub fork and isolated
worktree under the shared GitHub root. Reserve the narrowly affected paths when
the project supports reservations, and coordinate any conflict before editing.
Return a compact Agent Mail result with changed paths, revision, verification,
and any remaining blocker, using the completion-receipt standard when the work
is actually complete. Store durable operational lessons in Memory Fabric after
the action; it does not replace the reply or acceptance evidence.
