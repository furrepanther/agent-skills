# Primus Local Red-Team Gate Runtime

This directory is the shared, versioned runtime for the revised local
Red-Team Gate. It is intended to be runnable from both Primus and Datacube
through the shared `agent-skills` checkout. It is not the Primus Forge harness
and it does not promote or modify that unfinished research project.

## Contract

- Default inference is local-only through `http://127.0.0.1:11888/v1`.
- Run the gate with `--local`; the gate must not call llama.cpp directly.
- The gate runs the enabled SDLC lanes, then Grumpy as the hostile final lane.
- Complete source bytes, UTF-8 validity, full digests, duplicate paths, size
  boundaries, acceptance coverage, and cleanup evidence are fail-closed.
- The wrapper and checker share source-page and request-envelope limits from
  `lib/source_page_contract.py`: 112,000 source bytes per page and a 192 KiB
  serialized local request ceiling. Every page request must fit before dispatch;
  `request_envelope_too_large` is incomplete review evidence and blocks the gate.
- The selected base prompt and both compact/large-envelope prompt paths are
  checked against the canonical response contract before any lane dispatch.
  Stale config references fail with zero reviewer/router calls.
- When a complete packet exceeds the lane ceiling, the wrapper rehydrates and
  verifies the ordered UTF-8 `SOURCE_PAGES` sequence from the exact temporary
  pointer. Every enabled SDLC lane, Solid Snake, and the inline documentation
  pass receives a separate bounded packet for every page. The runner verifies
  that pages reconstruct each complete file before dispatch and records each
  lane's page indexes and digests.
- A reviewer may not call sibling pages missing just because one verified page
  is dispatched per request. The wrapper treats that complaint as a transport
  scope error only when the current page bytes, digest, byte range, complete
  parent pointer, and packet digest validate. It records the disposition; all
  substantive findings and the final all-page coverage check remain blocking.
- The local checker retries only HTTP 502 responses explicitly typed
  `structured_output_failed`, at most twice after the first attempt. Each retry
  requires the local router and adapter identity, waits for capacity using live
  router evidence, and records request/response hashes plus route metadata.
  Other HTTP errors, unverified routes, and exhausted retries fail closed; no
  cloud fallback is introduced.
- Grumpy receives the full acceptance criteria, all lane findings, every
  per-page route receipt, and the source-page coverage ledger. Receipt and
  finding compaction fails closed when the complete ledger cannot fit; it is
  never replaced by a success rollup or silently truncated.
- Temporary evidence uses the canonical loopback Mem0 API from
  `ANTIGRAVITY_MEMORY_API_URL`/`PRIMUS_MEMORY_API_URL` when supplied, otherwise
  `http://127.0.0.1:8001`; remote URLs and retired `18000`/`18001` defaults are
  rejected.
- Temporary evidence cleanup discovers the connected upstream's advertised
  tools. It uses `memory_delete` when present; if the healthy upstream omits
  that tool, it uses the exact local `/memory/delete` route and verifies the
  target through the local exact `/search` API. Cleanup does not fall through
  to semantic MCP retrieval when that authoritative exact API reports absence.
  A queued receipt is asynchronous, not a completed deletion: exact absence
  resolves it, while a still-present `pending_delete` record stops cleanup
  without replay. A timeout or contradictory receipt is reconciled by exact
  identity; never replay blindly, and resume from the verified manifest.
- Targeted repair may rebuild an affected lane from the authoritative packet,
  but it may not weaken a finding or retry an unchanged packet.
- Temporary generated configuration and review material belongs under `/tmp`;
  no scratch or review material belongs in a backup directory.
- No cloud credential or secret is included in this runtime.

## Usage

From the shared checkout:

```bash
skills/red-team-gate/runtime/primus-local-v1/bin/run-red-team-gate \
  --input /path/to/attested-packet.json \
  --output /tmp/primus-review/gate-result.json \
  --raw-dir /tmp/primus-review/gate-raw \
  --local
```

The packet must be constructed and attested by the shared Red-Team Gate
builder before dispatch. A valid HTTP response is not a promotion decision;
the result must show all expected lanes complete, Grumpy clean, no unresolved
findings, and an empty boat. Promotion still requires explicit owner approval.

## Provenance

The runtime is assembled from the reviewed Primus production wrappers and
their current prompts, schemas, reviewer profiles, and inference-mode helper.
The wrapper copies use runtime-relative defaults so the shared checkout works
under both `/linuxdata/Github/...` on Primus and `/mnt/linuxdata/Github/...`
on Datacube. The original production wrappers remain authoritative until an
owner-approved promotion.

See `MANIFEST.json` for exact source and bundle hashes, and `RUN.md` for the
cross-system installation/verification procedure.

No historical gate receipts are included in this runtime bundle. Every task
requires a fresh source-complete packet, new per-lane route receipts, a fresh
Grumpy result, and current cleanup evidence.
