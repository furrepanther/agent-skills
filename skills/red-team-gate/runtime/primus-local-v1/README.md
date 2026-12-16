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
  `lib/source_page_contract.py`: 18,000 UTF-8 source bytes per page and a
  60 KiB serialized local request ceiling. Every page request must fit before
  dispatch; `request_envelope_too_large` is incomplete review evidence and
  blocks the gate.
- The selected base prompt and both compact/large-envelope prompt paths are
  checked against the canonical response contract before any lane dispatch.
  Stale config references fail with zero reviewer/router calls.
- When a complete packet exceeds the lane ceiling, the wrapper rehydrates and
  verifies the ordered UTF-8 `SOURCE_PAGES` sequence from the exact temporary
  pointer. Every full-source SDLC lane and the inline documentation pass
  receive a separate bounded packet for every page. Solid Snake follows its
  12 KiB contract with explicitly named, byte-exact source excerpts, their
  full-file and excerpt hashes, and a reference to the same verified packet.
  Its receipt records focused-scope coverage; it must never be reported as
  reviewing every source page. The runner verifies full-source pages reconstruct
  each complete file before dispatch and records each lane's actual coverage.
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
- Grumpy receives the full acceptance criteria and findings, the route receipts
  for the exact source page under review, Solid Snake's bounded focused-scope
  receipts, and a parent-verified manifest digest/count for the complete prior
  receipt set and page plan. The wrapper validates all prior receipts and full
  coverage before building page-scoped requests. This avoids repeating every
  lane's receipts in every Grumpy prompt while preserving a verifiable global
  ledger. Receipt and finding compaction fails closed; no evidence is silently
  truncated or replaced by a success rollup.
- Every full-source lane and Grumpy request is preflighted with the exact child
  request builder against the live router's completion and prompt budget. The
  current local profile is `balanced_4k` with a 4,096-token completion ceiling;
  the selected profile and physical worker must be rechecked before each run.
- Temporary evidence uses the canonical loopback Mem0 API from
  `ANTIGRAVITY_MEMORY_API_URL`/`PRIMUS_MEMORY_API_URL` when supplied, otherwise
  `http://127.0.0.1:8001`; remote URLs and retired `18000`/`18001` defaults are
  rejected.
- Temporary-evidence deletion is synchronous and can wait on Mem0/Chroma CUD
  work. Its HTTP timeout is derived from
  `ANTIGRAVITY_MEM0_CUD_OP_TIMEOUT_S` plus 30 seconds (default 150 seconds);
  an explicit `ANTIGRAVITY_MEMORY_DELETE_HTTP_TIMEOUT_S` must exceed that
  operation timeout. A client timeout does not cancel a server-side delete.
  Before any retry, reconcile every exact child and the manifest through both
  REST and Common MCP. Cleanup resumes from the verified manifest, skips only
  records proven absent, and records an ambiguous delete response separately
  from a confirmed deletion. Uncertain state stops further writes.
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

The files under `verification/` are historical receipts retained for audit
context. Never use them to satisfy a lane, prove the current model route, or
claim an empty boat for a new task. Every task requires a fresh source-complete
packet, new per-lane route receipts, a fresh Grumpy result, and current cleanup
evidence.
