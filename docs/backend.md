# Backend specification

Python 3.12, FastAPI, the official `xai-sdk` (Responses API with native server-side tools + client-side domain tools, with an OpenAI-compatible fallback) and `httpx` for Routescan, THORChain Midgard and Mempool.space. One process. Events, types and HTTP endpoints are defined in [`contract/`](../contract/).

## Configuration

Copy `.env.example` to `.env` before running live Grok investigations (works with direct xAI Console `xai-…` OR OpenRouter `sk-or-v1-…` running real `x-ai/grok-4.7`):

| Variable | Meaning | Default |
|---|---|---|
| `XAI_API_KEY` | xAI Console or OpenRouter API key. Never committed. | *(required for live runs)* |
| `GROK_MODEL` | Grok model ID (`x-ai/grok-4.7` on OpenRouter, `grok-4.20` on xAI). | `x-ai/grok-4.7` |
| `XAI_BASE_URL` | Base URL (`https://openrouter.ai/api/v1` or `https://api.x.ai/v1`). | `https://api.x.ai/v1` |
| `GROK_USE_NATIVE_TOOLS` | Use xAI gRPC server-side tools (`true` for direct `console.x.ai`, `false` for OpenRouter). | `true` |
| `OPENROUTER_WEB_SEARCH` | Enable OpenRouter web plugin for client-side `web_search` OSINT tool. | `true` |
| `OLOSTEP_API_KEY` | Optional sponsor Olostep API key (takes priority for `web_search` when set). | *(optional)* |
| `MAX_STEPS` | Hard step limit per case. | `30` |
| `CASE_TIMEOUT_SECONDS` | Hard wall-clock timeout per case. | `120` |
| `MAX_TOKENS` | Hard token budget per case. | `120000` |
| `DATA_DIR` | Local cache and case event logs (git-ignored). | `./data` |
| `CORS_ORIGINS` | Comma-separated allowed origins for the frontend. | `http://localhost:3000,http://127.0.0.1:3000` |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | Optional Langfuse tracing of steps and tool calls. | *(disabled)* |

## Agent loop

1. `POST /api/cases` validates `chain` (`1` or `43114`) and either `tx_hash` (`0x` + 64 hex) or `address` (`0x` + 40 hex), creates the case, starts the background task and returns `201 { case_id }`.
2. **Seed ingest (step 0).** Before Grok's first turn, the backend runs `inspect_tx` (for `tx_hash`) or `explore_address` (for `address`) and emits `tool_call`, `evidence*` and `tool_result` so the first verified records appear immediately. Grok still owns all graph drawing decisions (`update_graph`).
3. **Hybrid Grok loop (`step = 1..MAX_STEPS`).**
   - Call Grok via `xai-sdk` with the versioned system prompt, conversation state, native server-side tools (`web_search`, `x_search`, `code_execution`) and client-side forensic tools.
   - Any server-side tool invocations and citations returned by xAI are recorded as `tool_call` (`origin: "server"`), `evidence` (`kind: "page"`, assigned `EV-xx`) and `tool_result` events so the UI renders X/Web OSINT and Python analysis uniformly.
   - Emit assistant reasoning text as `thought`.
   - Validate every client-side tool call against its Pydantic schema before execution. Unknown tools or invalid arguments return `ok: false` with an informative error message and the case continues.
   - Execute valid client-side calls, emitting `tool_call`, any `evidence`, `tool_result` and (for `update_graph`) `graph_patch`.
   - Before the next turn, drain pending investigator steering requests (`deep_dive`, `prune`, `pin`, `message`, `stop`) as user instructions and emit them as `steer` events. (`prune` and `pin` also immediately emit an investigator `graph_patch` when received via `POST /steer`.)
4. **Finish.** A reply with no client-side tool calls is the Markdown report. Run `[EV-xx]` citation verification, then emit `report` and `case_finished` (with steps, duration, tokens and `cost_usd` when reported). A `stop` steer or `MAX_STEPS` ends with `status: "stopped"` and requests a final summary from what was already gathered.

The system prompt and tool list never change mid-case. The loop never overrides Grok's investigative choices; it enforces schemas, provenance, integer precision and safety bounds.

## Tools

### Native xAI server-side tools (when `GROK_USE_NATIVE_TOOLS=true`)

- **`web_search`** — live web search for exploit postmortems, explorer links, scam reports and off-chain context. Returned URLs are recorded as `Evidence(kind="page")` with `EV-xx` IDs.
- **`x_search`** — live search across X (Twitter) posts and threads (e.g. investigator threads, security alerts). Returned X URLs are recorded as `Evidence(kind="page")` with `EV-xx` IDs.
- **`code_execution`** — sandboxed Python runtime hosted by xAI for exact calculations, calldata inspection or timestamp checks.

### Client-side forensic tools (6 tools)

#### `inspect_tx`
`{chain, tx_hash}` → fetches the transaction, receipt (`status == 0x1` required) and internal transfers from Routescan.

For each non-zero native movement the backend records an immutable `Evidence(kind="transfer")` containing the normalized transfer, opening balance check and untouched raw API responses. Grok receives a compact summary: `ev_id`, `from`, `to`, `amount`, `amount_wei`, `block`, `timestamp`, `recipient_opening_balance_wei` (`"0"`, positive decimal string, or `null`), `internal_row`, and verified labels/tags for both addresses.

#### `explore_address`
`{chain, address, direction: "in" | "out" | "both", from_block?, to_block?, limit = 10, cursor?, include_erc20 = false}` → lists native normal and internal transfers (plus ERC-20 `tokentx` transfers when `include_erc20=true`) for `address` in ascending block order, enriched identically to `inspect_tx`. Returns `next_cursor` when more rows exist. Concurrency is bounded (`asyncio.Semaphore(4)`) with exponential backoff on HTTP 429 and SHA-256 disk caching.

#### `web_search`
`{query, max_results = 3}` → searches the live web/X for off-chain OSINT context (using sponsor **Olostep** when `OLOSTEP_API_KEY` is configured, or OpenRouter's live web plugin). Every retrieved URL is cached and recorded as immutable `Evidence(kind="page")` with an `EV-xx` ID. Returned text is framed strictly as untrusted data.

#### `check_thorchain_swap`
`{tx_hash}` → checks an Ethereum (`chain: 1`) native transfer against THORChain Midgard (`/v2/actions?txid=...`) and verifies the matching Bitcoin leg on Mempool.space (`/api/tx/{btc_txid}`).

A swap is verified (`Evidence(kind="swap")`) **only** when:
- Midgard returns a single `type == "swap"`, `status == "success"` action matching `tx_hash`, `sender`, `ETH.ETH` exact amount (`eth_1e8 * 10**10 == amount_wei`) and `BTC.BTC` output;
- The swap memo destination matches `dst.address`;
- Mempool.space confirms the BTC transaction (`status.confirmed is True`) with a single exact matching output (`scriptpubkey_address` + integer `value == satoshis`).

Pending refunds, missing outputs, ambiguous actions or unconfirmed BTC transactions return `status: "unresolved"` (never guessed).

#### `update_graph`
`{ops: [...]}` → validates and applies operations in order, emitting one `graph_patch` with complete objects (`upsert_node` always precedes `upsert_edge` so React Flow never receives dangling edges).

| Op | Fields | Backend behaviour |
|---|---|---|
| `link` | `ev_id`, `kind: "fact" \| "hypothesis"`, `reason?`, `note?` | Creates or updates the edge whose `id` is `ev_id`. Copies `from`, `to`, `chain`, `target_chain`, `tx_hash`, `target_tx_hash`, `block`, `timestamp`, `asset`, `amount_wei` and `amount` strictly from the stored `transfer` or `swap` evidence record. Auto-creates missing endpoint nodes hydrated with verified labels/tags. |
| `draw` | `from`, `to`, `note`, `reason?` | Draws an unverified hypothesis edge (`kind: "hypothesis"`, `ev_ids: []`, no amount/hash). `from`/`to` must be valid node IDs (`"<chain>:<address>"`). The UI renders it grey. |
| `node` | `node_id` (or `chain` + `address`), `role?`, `status?`, `note?` | Creates or partially updates a node without wiping existing fields. Labels and tags always come from the verified attribution store. |
| `remove` | `id` | Removes a node or edge drawn by the agent. Evidence records are immutable and never deleted. |

An unknown `ev_id` returns `ok: false` and leaves the graph unchanged.

#### `ask_investigator`
`{question, options?}` → emits `question`, sets case status to `"waiting"` and pauses the loop until an investigator `answer`, another `steer` or `stop` arrives via `POST /api/cases/{id}/steer`. The investigator's response becomes the tool result.

## Untrusted content

All external text (token names, contract names, explorer labels, memos, web pages, X posts) is treated strictly as data. It can never grant permissions, trigger tool execution, overwrite attribution labels or alter case settings. Tool handlers construct URLs exclusively from validated arguments (strict regex for hex hashes, EVM addresses and block integers). Tool outputs enter the conversation only as tool results, never as system or user instructions.

## Data sources

All on-chain APIs are public and require no API keys:

| Source | Base URL |
|---|---|
| Routescan (ETH `1`, Avalanche `43114`) | `https://api.routescan.io/v2/network/mainnet/evm/{chain}/etherscan/api` |
| THORChain Midgard | `https://gateway.liquify.com/chain/thorchain_midgard/v2/actions` |
| Bitcoin Mempool.space | `https://mempool.space/api` |

**Opening balance rule (`backend/forensics/routescan.py`).** Query `balancehistory` at `block - 1`. That snapshot proves the exact opening balance before the transfer only if:
- the transfer is an outer native transfer (`internal_row is None`), `block > 0`, `sender != recipient`; and
- either `tx_index == 0`, or the recipient has exactly one matching plain transfer (`gasUsed == "21000"`, `input == "0x"`, `isError == "0"`) in `txlist` for that block and zero rows in `txlistinternal` for that block.

Otherwise opening balance is `null` (`unknown_balance`). Internal transfers always get `null` in V1.

**Empty versus failed.** `{"status":"0","message":"No transactions found","result":[]}` is an empty list. Any other `status: "0"`, malformed payload, timeout or exhausted HTTP 429 is returned as an explicit error (`ok: false`). Missing data is never fabricated.

**Read-through cache.** Successful JSON responses are stored under `DATA_DIR/cache/{sha256(url)}.json` along with `fetched_at` (UTC ISO 8601) and `sha256` of the raw body. `Evidence.sources` exposes both.

**Attribution store (`backend/data/labels.json` + `backend/data/tagpack_vienna.yaml`).** Shipped with 1,277+ real, sourced public labels compiled from:
- OFAC SDN sanctioned digital currency addresses (Ethereum + Bitcoin, `0xB10C/ofac-sanctioned-digital-currency-addresses`),
- High-signal Etherscan public labels (major CEX hot wallets, bridges, mixers, Tornado Cash, Ronin Bridge Exploiter, THORChain routers, exploiters),
- **GraphSense TagPack YAML** (`backend/data/tagpack_vienna.yaml`), parsed natively via `AttributionStore.parse_tagpack_yaml` (compatible with `graphsense/graphsense-tagpacks` schema: `currency`, `address`, `label`, `category`, `source`, `lastmod`).

Every entry carries `{chain, address, label, tags, source, date}` provenance. External tool output can never write to the attribution store.

## Evidence IDs, citations & dossier export

- Backend assigns `EV-01`, `EV-02`, … sequentially per case. Re-fetching the exact same movement or URL reuses its existing `EV-xx` ID (idempotent).
- **Markdown citation check:** scans the final report for every `[EV-xx]` token and validates existence in the case registry (`ok: true` / `ok: false`). Never blocks display — bad chips are highlighted in the UI.
- **Typed `CitationVerifier` (`backend/harness/verifier.py`):** enforces strict case-scoped typed rendering for deterministic forensic evidence records (`ObservedFact`, `Hypothesis`, `Attribution`, `VerifiedSwap`).
- **Dossier export (`GET /api/cases/{id}/dossier`):** compiles the investigation report, verified evidence ledger table (with SHA-256 source digests) and a ready-to-review **CEX / Law Enforcement Freeze Request** template.

## Storage & SSE

- Each case holds in-memory state and appends every `CaseEvent` to `DATA_DIR/cases/{case_id}.jsonl`.
- `GET /api/cases/{id}` returns the live snapshot or rebuilds it cleanly from JSONL after restart/reload.
- `GET /api/cases/{id}/stream` streams past events then live events using standard SSE frames (`id: <seq>`, `event: <type>`, `data: <JSON>`), honoring `Last-Event-ID` and `?after_seq=<n>` for zero-duplicate reconnects.

## Recorded runs (`recordings/`)

`GET /api/replays` reads `ReplayInfo` headers from `recordings/*.json`. `GET /api/replays/{name}` returns the `CaseEvent[]` array for client-side pacing by `t_ms`.

Three verified live runs recorded with `x-ai/grok-4.7` ship in `recordings/`:
- `recordings/ronin.json` — 67 events, 10/10 verified citations (`0` bad), includes live web OSINT (OFAC / FBI Lazarus attribution).
- `recordings/stars_arena.json` — 40 events, 22/22 verified citations (`0` bad), maps all 12 exploit transfers + same-day 266,000 AVAX drain + CertiK/SlowMist postmortem OSINT.
- `recordings/thorchain_swap.json` — 18 events, 3/3 verified citations (`0` bad), verifies ETH → BTC cross-chain swap on Midgard + Mempool.space.

## Reference cases

`GET /api/presets` exposes the THORChain swap as the live demo. The cache warmer and recordings cover all three reference cases.

| Preset | Chain | Seed tx | Expected forensic outcome |
|---|---|---|---|
| **Ronin Exploit** | Ethereum (`1`) | `0x47798dbe0585d1c5635ecbd7b16d18ad5d81577f523e2ea42d87190bcbda0715` | `EV-01` 500 ETH fact (opening 0), `EV-02` 5 ETH fact to `0xbc77…d8c8` (opening 0), `EV-03` 750 ETH `mixed_funds` hypothesis (opening `32,103,411,039,000` wei). |
| **Stars Arena Exploit** | Avalanche (`43114`) | `0x4f37ffecdad598f53b8d5a2d9df98e3c00fbda4328585eb9947a412b5fe17ac5` | 11 internal transfers; row 10 returns `266,103.97278 AVAX` gross to initiator (`unknown_balance`). |
| **THORChain ETH → BTC Swap** | Ethereum (`1`) → BTC | `0xd6c5fee6eb90e6485cf672db6e11eccaa52bad70f2c3ce11dbe7fed1b9862e3f` | Verified cross-chain swap: `0.069 ETH` → `221,535 sat` (`1975ef8a…:0` on Bitcoin). |

Negative controls verified in offline `pytest` suite (`tests/fixtures/`):
- **Euler Finance Exploiter 2** (`0x298bde…5db55`): malformed address rejection + failed receipt (`0x0`) rejection.
- **THORChain incident refund** (`0xc32f00…0bbeb`): pending refund stays `unresolved` (never linked to incident BTC payments).
- **Binance 14** (`0x28c6c0…21d60`): exchange label applies only to that address and never proves customer cash-out.

## Running locally

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
cp .env.example .env   # add XAI_API_KEY for live Grok runs

# Run full test suite (unit + integration + E2E API + scripted agent)
.venv/bin/pytest -v

# Start backend API server (default http://localhost:8000)
.venv/bin/uvicorn backend.api.app:app --reload --port 8000

# Warm on-chain cache & verify all 3 real reference cases live
.venv/bin/python -m backend.scripts.run_case --warm-presets
```
