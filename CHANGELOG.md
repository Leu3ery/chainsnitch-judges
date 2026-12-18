# Changelog

## V1.3 — GraphSense TagPack YAML & Official xAI SDK Grok 4.7 Recordings · 2026-12-18

- **GraphSense TagPack YAML (`backend/forensics/labels.py`, `backend/data/tagpack_vienna.yaml`):**
  - Added native GraphSense TagPack YAML parser (`AttributionStore.parse_tagpack_yaml`) overlaying `*.yaml` tagpacks onto `labels.json` with full `source`/`lastmod` provenance and tag merging (1,277+ sourced attributions including `THORChain Router v4` on Ethereum and Stars Arena on Avalanche).
- **Official `xai-sdk` `grok-4.7` Live Runs (`recordings/`):**
  - Re-recorded `recordings/ronin.json` (with live server-side `x_keyword_search` / `x_search` + `web_search` citations) and `recordings/thorchain_swap.json` (with `THORChain Router v4` GraphSense TagPack attribution) directly on official `api.x.ai` (`xai-sdk`, `grok-4.7`).
  - Added `pyyaml` to `pyproject.toml`, verified Olostep live OSINT integration, and synced `.env.example`, `docs/backend.md`, and `README.md`.
- **Verified:**
  - `pytest -v`: **48 passed** (including GraphSense TagPack YAML overlay & Olostep availability tests).
  - `tsc --strict --noEmit`: 100% pass across `contract/types.ts` and all 3 real `recordings/*.json`.

## V1.2 — Live Grok 4.7 Verification, Real Recordings, Address Seed, ERC-20 & Web OSINT · 2026-12-18

- **Live Grok 4.7 Verification & Real Recordings (`recordings/`):**
  - Ran all 3 reference cases live with `x-ai/grok-4.7` (via OpenRouter) + live web OSINT + real cached Routescan/Midgard/Mempool data and saved 3 real replayable runs served by `GET /api/replays`:
    - `recordings/ronin.json` (67 events, 3 edges: 500 ETH fact, 5 ETH fact, 750 ETH `mixed_funds` hypothesis, live OFAC/FBI Lazarus web OSINT, 10/10 valid citations, 0 bad).
    - `recordings/stars_arena.json` (40 events, 13 edges across Avalanche C-Chain including the 266,103.97278 AVAX drain + autonomously discovered same-day 266,000 AVAX transfer + CertiK/SlowMist web OSINT, 22/22 valid citations, 0 bad).
    - `recordings/thorchain_swap.json` (18 events, verified ETH → BTC cross-chain swap `0.069 ETH → 221,535 sat`, 3/3 valid citations, 0 bad).
- **Backend Enhancements (`backend/`):**
  - Added `backend/forensics/osint.py` (`web_search` client tool backed by sponsor Olostep when `OLOSTEP_API_KEY` is set or OpenRouter live web plugin, with SHA-256 disk caching and immutable `Evidence(kind="page")`).
  - Added wallet-address seeding (`POST /api/cases` accepts `tx_hash` OR `address`) for live arbitrary-wallet demos.
  - Added optional ERC-20 token transfer support (`include_erc20=true` via Routescan `tokentx`) with strict untrusted token-symbol sanitization.
  - Added hard execution caps (`CASE_TIMEOUT_SECONDS=120`, `MAX_TOKENS=120000`) alongside `MAX_STEPS` and loop detection, plus OpenRouter `usage.cost` capture.
- **Verified:**
  - `pytest -v`: **46 passed** in 0.72s (including new address-seed, token-budget, and ERC-20 sanitization tests).
  - `tsc --strict --noEmit`: passed 100% on `contract/types.ts`, `contract/ronin_events.json`, and all 3 real `recordings/*.json` streams.

## V1.1 — Complete Hybrid Backend, Real Labels & Verified Contract · 2026-12-18

- **Contract & Docs (`contract/`, `docs/backend.md`, `README.md`, `agent.md`):**
  - Finalized `contract/types.ts` for frontend handoff: added `"btc"` chain support for verified cross-chain swaps, `"swap"` evidence kind, `origin: "client" | "server"` on `tool_call`, `label_tags`, `pinned`, `CaseSnapshot.report` with preserved `citations`, `pending_question`, `GET /api/health`, `GET /api/presets`, `GET /api/cases`, `GET /api/cases/{id}/dossier`, and unified replay on `GET /api/replays/{name}`.
  - Aligned `contract/ronin_events.json` (`steer.action: "answer"`, `explore_address` args, OFAC tags) and documented SSE reconnection via `Last-Event-ID` / `?after_seq=`.
- **Forensics & Data (`backend/forensics/`, `backend/data/labels.json`):**
  - Implemented strict integer-only `evidence.py`, async `RoutescanClient` (Ethereum `1` + Avalanche `43114`) with SHA-256 read-through disk cache, bounded concurrency (`Semaphore(4)`), and HTTP 429 exponential backoff, plus `ThorchainClient` (`swaps.py`) verifying ETH → BTC swaps strictly across Midgard and Mempool.space.
  - Built `backend/data/labels.json` with 1,276 real sourced attribution entries (OFAC SDN ETH + BTC, high-signal Etherscan exchanges/bridges/mixers/exploiters, and Avalanche Stars Arena).
- **Hybrid Grok Agent & FastAPI Server (`backend/harness/`, `backend/api/`, `backend/scripts/`):**
  - Built `XaiSdkSession` on official `xai-sdk` (Responses API) combining server-side `web_search`, `x_search`, and `code_execution` with 5 validated client-side tools (`inspect_tx`, `explore_address`, `check_thorchain_swap`, `update_graph`, `ask_investigator`), plus an OpenAI-compatible fallback and optional Langfuse trace hook.
  - Built `CaseStore` with immutable `EV-xx` evidence hydration (Grok never fabricates graph amounts/hashes), `upsert_node`-before-`upsert_edge` ordering, instant investigator `prune`/`pin` patches, append-only JSONL persistence/reload, loop guard, `[EV-xx]` citation verifier, and one-click Markdown + CEX Freeze Request dossier builder.
  - Added FastAPI server with CORS, SSE (`id: seq`, `Last-Event-ID`, keepalive pings), 3 curated 1-click presets (`GET /api/presets`), and `backend/scripts/run_case.py` CLI runner.
- **Verified:**
  - `pytest -v`: **44 passed** (restored 35 SHA-256 fixture & forensic unit/replay tests from `d001d8f` + 9 new unit, security, API, SSE, steering, dossier, loop-guard, Ronin/Stars Arena/THORChain E2E tests).
  - Live public API verification (`python -m backend.scripts.run_case --warm-presets`): verified all 3 real reference cases live against Routescan, Liquify Midgard, and Mempool.space (116 SHA-256 cached snapshots; second run completes in 0.77s).
  - Strict TypeScript parity: `tsc --strict --noEmit` passed on both `contract/ronin_events.json` and live serialized FastAPI payloads (`HealthResponse`, `PresetCase[]`, `CaseSnapshot`, `CaseEvent[]`, `Evidence`, `DossierExport`, `CaseSummary[]`).
  - Live `uvicorn` smoke test verified `/api/health`, `/api/presets`, CORS preflight for `http://localhost:3000`, and `/openapi.json`.

## V1 — Specification and frontend contract · 2026-12-18

- **Product:** a Grok agent investigates a stolen-funds transaction, draws a live money-flow graph and writes a cited report. The investigator steers it from the graph.
- **Architecture:** one agent loop with four tools (`inspect_tx`, `explore_address`, `update_graph`, `ask_investigator`). Grok owns every decision. The backend runs tools, assigns evidence IDs, fills edge values from stored records and streams events. No runtime policy switches.
- **Contract:** `contract/types.ts` defines SSE events, graph objects, evidence and endpoints. `contract/ronin_events.json` is a 23-event example case built from real Routescan captures. Recorded real runs will live in `recordings/` and replay through the same UI.
- **Docs:** README rewritten as the product page. `docs/backend.md` specifies the loop, tool schemas, system prompt, Routescan queries, opening-balance rule, cache, storage, recordings, reference cases and tests.
- **Rules kept from earlier designs:** tool arguments are validated against their schema and errors return to Grok; fetched content is data and cannot trigger actions; THORChain swaps need a matching memo, and incident membership alone stays `unresolved`; a case is recorded only after five consecutive clean live runs.
- **Research:** the original strategy playbook from `716cea5` (English and Ukrainian) is kept in `docs/research/` with a note that its architecture is superseded.
- **Removed:** the later planning documents, architecture boards, test plan and the team engineering standard. They described earlier designs (a Python-led state machine, then runtime guardrail switches) that V1 replaces. All remain in Git history before this release.
- **Verified:** `tsc --strict` compiles the types with the example stream. A script checked event order, required fields, node references and evidence references. All local Markdown links resolve.

## Before V1

Planning on 2026-12-18 went through a strategy playbook (`716cea5`), a Python-led harness with ten deterministic tools (`3f64c6b`), a prototype with 35 offline tests and 37 recorded API responses (`90f6ee8`, `d001d8f`), hybrid runtime switches (`b9b88ad`), a return to documentation only (`1f7f813`) and an LLM-first revision (`986761e`). The recorded responses in `d001d8f` remain the source for tests and the example contract.

## Judges' release

Combined the backend from jjsnot/ChainSnitch at 74890b8 with the Next.js investigation workspace. Added Docker Compose deployment, a judge walkthrough, and per-case model key isolation. Verified 50 backend tests, two frontend tests and TypeScript checks.

## THORChain live demo

Use one live ETH-to-BTC investigation on the start screen. The presets endpoint now returns only THORChain. All three recordings and cache-warming cases remain available. Verified the preset ID and chain in the API suite, ran 50 backend and two frontend tests, and checked TypeScript.
