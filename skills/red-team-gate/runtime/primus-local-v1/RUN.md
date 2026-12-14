# Running the Shared Gate

1. Verify the shared checkout is current and clean enough for this runtime;
   do not overwrite unrelated dirty work.
2. Run the local inference preflight on the host that will execute the gate and
   verify the canonical loopback router, physical model, cloud-fallback-off
   state, completion profile, prompt allowance, and per-slot context before any
   temporary evidence pointer is written. Also verify that the selected base
   prompt plus compact and large-envelope prompts require the canonical response
   fields. A stale prompt or unsupported token budget must stop before review
   side effects.
3. Construct the packet with the shared builder and verify its serialized
   digest before dispatch.
4. Preflight every full-source and Grumpy page request with the exact child
   request builder and live router prompt-budget guard. Source pages are capped
   at 18,000 UTF-8 bytes and complete serialized local requests at 60 KiB; an
   oversized page or request is a delivery failure and must be split and
   rechecked before dispatch. Grumpy receives only the current page's route
   receipts plus parent-verified global page-plan and receipt-manifest digests;
   the parent must validate every full-source receipt before dispatch. Preflight
   Solid Snake's explicitly selected, byte-attested excerpt packets separately
   and keep each under its 12 KiB limit. Record that lane as focused excerpt
   coverage, never as full-page coverage.
5. Run `bin/run-red-team-gate` with `--local`, an explicit input packet, an
   output file, and a task-scoped raw-output directory under `/tmp`.
6. Require all enabled lanes, Grumpy, inline documentation, and cleanup proof
   to complete with no warnings, errors, unresolved findings, or `unknown`.
7. Preserve the result and bounded evidence paths as the review receipt. Do not
   promote or alter production solely because the command returned zero.

The checker may perform at most two local retries after an explicit
`structured_output_failed` HTTP 502. It must verify local router/adapter
headers before retrying, wait on live capacity evidence, and preserve hashes
and route metadata for each failed attempt. Generic 502s and ambiguous routes
are never retried. A verified page-scope complaint may be recorded as
nonblocking only after its exact page and parent receipt validate; independent
findings and aggregate page-coverage failures remain blockers.

The launcher creates one temporary host-specific config from
`config/reviewers.template.json` and removes it on normal exit. It sets
`PYTHONPATH` only for the child process and never installs packages or mutates
the host interpreter.

The only supported cross-system control transport remains SSH TCP/22. TCP
22022 is filesystem sharing only. Agent Mail work orders go to Datacube's
canonical `PurpleCanyon` identity after peer preflight and authenticated
receipt. Primus's logical owner and sender is `RoseStone`; `TealCove` is
transport-mailbox metadata only and must never be treated as an owner or sender.
`SwiftCat` is retired and must not be used as an identity or transport mailbox.
