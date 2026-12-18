# ChainSnitch

Trace stolen crypto with Grok. Follow transfers on a live graph, inspect the evidence behind each link, and export a cited investigation report.

**[Launch ChainSnitch](https://chainsnitchmain.leuzery.online)** · [Watch the Ronin replay](https://chainsnitchmain.leuzery.online/#replay/ronin) · [Run locally](#quickstart-backend)

[![ChainSnitch tracing the Ronin exploit. Solid green lines show the 500 ETH and 5 ETH transfers. A dashed orange line marks the 750 ETH mixed-funds hypothesis.](docs/screenshots/cs-graph.png)](https://chainsnitchmain.leuzery.online/#replay/ronin)

## From transfer to report

| Inspect the source | Review the findings |
| --- | --- |
| [![Evidence EV-01 showing the 500 ETH transaction hash, block and addresses](docs/screenshots/cs-evidence.png)](docs/screenshots/cs-evidence.png) | [![Grok report with citations to the Ronin transaction records](docs/screenshots/cs-report.png)](docs/screenshots/cs-report.png) |
| Select a transfer to see its transaction hash, block and exact amount. | Open a citation to verify the claim against the original record. |

Try the [recorded Ronin investigation](https://chainsnitchmain.leuzery.online/#replay/ronin) without an API key. Compare the first 500 ETH deposit with the later 750 ETH deposit. The recipient already held funds when the second deposit arrived, so the graph marks the attribution as a hypothesis.

Built for Grok Build Hackathon Vienna, December 2026.

## Reference cases

Choose **Live demo → THORChain Cross-Chain Swap** to run a fresh ETH-to-BTC investigation. All three cases are available under **Recorded runs**.

1. **Ronin exploit (Ethereum):**
   - [Transaction 1](https://etherscan.io/tx/0x47798dbe0585d1c5635ecbd7b16d18ad5d81577f523e2ea42d87190bcbda0715): the OFAC-sanctioned Ronin Bridge Exploiter sends 500 ETH to `0x9fae…533f`, which held **0 wei** before. Solid `fact` edge.
   - [Transaction 2](https://etherscan.io/tx/0xc8330a1f61a513ae7d0e0fe825bf4d1ca50dcd1b3d6805e16a340696ff096f1c): `0x9fae…533f` sends 5 ETH to another empty address (`0xbc77…d8c8`). Solid `fact` edge.
   - [Transaction 3](https://etherscan.io/tx/0xb4a10ba6d65564b7c16301c160d6cc20c302930372bbc7b6ae8b6c7c00e6329b): the exploiter sends 750 ETH more to `0x9fae…533f`, which still holds `32,103,411,039,000` wei. Later outflows mix deposits → Grok draws this edge **dashed** as `mixed_funds`.
2. **Stars Arena exploit (Avalanche C-Chain):** [0x4f37…17ac5](https://snowtrace.io/tx/0x4f37ffecdad598f53b8d5a2d9df98e3c00fbda4328585eb9947a412b5fe17ac5) — 11 internal transfers; the last returns `266,103.97278 AVAX` gross to the initiator (`unknown_balance`).
3. **Cross-chain THORChain swap (Ethereum → Bitcoin):** [0xd6c5…62e3f](https://etherscan.io/tx/0xd6c5fee6eb90e6485cf672db6e11eccaa52bad70f2c3ce11dbe7fed1b9862e3f) (`0.069 ETH`) verified via Midgard memo & Mempool.space to [1975ef8a…:0](https://mempool.space/tx/1975ef8a785cc162f451a638f834db43f5f0c67aaa5b3b1b728bdfc9fd5c26c6) (`221,535 sat` BTC).

## How it works

```mermaid
flowchart LR
    UI["Next.js + React Flow"] -- "POST /cases, /steer · GET /dossier" --> API["FastAPI"]
    API -- "SSE (id: seq)" --> UI
    API --> Loop["Hybrid Agent Loop"]
    Loop <-- "xai-sdk (Responses API)" --> Grok["Grok + web_search · x_search · code_execution"]
    Loop --> Tools["inspect_tx · explore_address · check_thorchain_swap · update_graph · ask_investigator"]
    Tools --> Chain["Routescan (ETH/AVAX) · Midgard · Mempool.space (+ SHA-256 cache)"]
    Tools --> Labels[("OFAC + Etherscan Attribution Store")]
    Tools --> Ev[("Immutable Evidence EV-01…")]
```

One agent and one loop. Grok decides every investigative step: what to trace on-chain, what to search on X/Web, what to draw, when to ask the investigator and when to write the report. The backend validates arguments, executes forensic tools, assigns immutable `EV-xx` records, hydrates edge values from stored data and streams SSE events.

## Why not just give a generic agent an explorer API?

1. **No invented numbers.** Grok never writes a hash, address or amount into a verified edge. It calls `update_graph` with an `ev_id`, and the backend copies exact integer values from the stored API response. Unbacked edges stay grey.
2. **Forensic context in every tool result.** Each transfer arrives with exact integer wei, verified opening balance before credit, and sourced OFAC/Etherscan labels — plus cross-chain THORChain swap verification and native Grok X/Web OSINT.
3. **A graph you can steer.** Branching multi-chain money flows do not fit in a terminal transcript. The investigator sees facts vs hypotheses at a glance and redirects the agent with a click.

## Evidence rules

- Recipient opening balance **0 wei** (verified isolated credit) → **fact** (solid edge).
- **Positive** opening balance → **hypothesis** (`mixed_funds`, dashed edge).
- Missing, imprecise or internal-transfer balance → **hypothesis** (`unknown_balance`, dashed edge). The movement itself is always preserved.
- Cross-chain THORChain swaps require an exact single-action Midgard match, memo destination match and confirmed Bitcoin output; otherwise `unresolved`.
- Address labels carry explicit `source` and `date` provenance; a label applies only to that address and never by itself proves cash-out.
- Reports separate **Facts**, **Hypotheses** and **Open questions**, cite `[EV-xx]` for every claim, and export directly into a structured dossier + CEX freeze-request template.

## Quickstart (Backend)

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
cp .env.example .env           # set XAI_API_KEY for live Grok runs

# Run offline + integration + API test suite
.venv/bin/pytest -v

# Start FastAPI server on http://localhost:8000 (Swagger docs at /docs)
.venv/bin/uvicorn backend.api.app:app --reload --port 8000

# Verify & warm cache for all 3 real reference cases on live public APIs
.venv/bin/python -m backend.scripts.run_case --warm-presets
```

## Quickstart (Screens)

With the backend running on port 8000, use Node.js 24 in a second terminal.

```bash
cd frontend
npm ci
npm test
npm run typecheck
npm run dev
```

Open [localhost:3000](http://localhost:3000). Set `CHAINSNITCH_API` to change the upstream API origin.

## Deploy with Dokploy

Select this repository and branch in a Docker Compose project. Use `compose.yaml` and provide the backend settings from `.env.example` in the compose project's .env file. Set `XAI_API_KEY` for live investigations. The compose file routes HTTPS for `chainsnitchmain.leuzery.online` to the web service through Dokploy's external `dokploy-network`. Point the domain at the Dokploy host. The API stays on the project network. The named volume persists case history and cached source responses. On a host with Dokploy Traefik, the equivalent CLI deployment is `docker compose up -d --build`.

Verify `/api/health`, open `/api/replays`, and inspect a transfer in the Ronin recording. Cases and their dossiers are shared with site visitors. Use public blockchain data for the demonstration.

## Repository

| Path | Contents |
|---|---|
| [`contract/`](contract/) | Shared TypeScript types, integration guide and Ronin example stream (`tsc --strict` verified) |
| [`backend/`](backend/) | FastAPI server, hybrid `xai-sdk` Grok agent loop, Routescan/Midgard/Mempool/Olostep clients, OFAC + GraphSense TagPack YAML attribution store, verifier and dossier export |
| [`docs/backend.md`](docs/backend.md) | Complete backend specification, API, tool schemas & GraphSense TagPack reference |
| [`recordings/`](recordings/) | 3 real live `grok-4.7` runs (`ronin`, `stars_arena`, `thorchain_swap`), zero hallucinated citations, served via `GET /api/replays` |
| [`tests/`](tests/) & [`evals/`](evals/) | 50 unit, integration, E2E API tests and 37 SHA-256 pinned real blockchain captures |
| [`docs/research/`](docs/research/) | Pre-build hackathon research playbook (architecture sketch superseded) |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |
| [`agent.md`](agent.md) | Rules for coding agents working in this repo |

## Known limitations

- A zero opening balance describes native funds at that block. It does not prove ownership or intent.
- No FIFO or haircut allocation. After funds mix, ChainSnitch explicitly marks `mixed_funds` instead of inventing an allocation rule.
- Internal transfers preserve direction and exact value, while opening balance stays `unknown_balance` until pre-credit state is indexed.
- An exchange label cannot by itself prove a specific customer's cash-out.
- Explorer responses are point-in-time snapshots. ERC-20 token decoding, clustering and mixer heuristics come after V1.
