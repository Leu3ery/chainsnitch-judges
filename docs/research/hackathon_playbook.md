# ChainSnitch — Strategic Playbook for Winning Grok Build Hackathon Vienna

> **Research notes, written before the build (commit `716cea5`).** Hackathon facts, competitors, investigator workflow, papers and data sources. The architecture sketched here (only Python writes the graph, ten deterministic tools, a state machine) is superseded by the [README](../../README.md) and [backend spec](../backend.md). The V1 demo case is Ronin, not a cross-chain heist. A later check found no verifiable ETH→BTC link for the THORChain exploit, so that case stays `unresolved`.

> **Goal:** Win **1st Place Overall (€1,500)** by SpaceXSI AND the **Crypto Challenge (€500)** by Crypto Club Vienna & Team1 simultaneously = **€2,000**.
> Core event rule: **"No pitch decks. No slideware. Just agents that work."** Everything comes down to a razor-sharp 2–3 minute live working demo.

---

## 1. Hackathon Intelligence (Verified Luma Facts + Non-Obvious Insights)

### Core Facts (`luma.com/spacexai-vienna`)
- **Event Name:** Grok Build Hackathon Vienna (hosted by **SpaceXSI for Vienna**)
- **Venue:** WU Library & Learning Center, Vienna (300 seats)
- **Team Format:** Solo or teams up to 4 (teams lock at 12:00)
- **Schedule (Friday, December 18, 10:00–21:00 CET):**
  - `10:00` — Doors open
  - `12:00` — Build starts (**only 6 hours of on-site building!**)
  - `18:00` — Build ends
  - `18:00–19:30` — Judging and food (**90 minutes for ~75–100 teams → you get 2–3 minutes to demo!**)
  - `19:30–20:30` — Winners announced and live stage demos
- **On-Site Credits:** Distributed for **all Grok models, Grok Build, Grok Bot, and Mazed** (*"Spend them all. That's the point."*).
- **Prize Pool (€4,000 cash + €500 credits):**
  1. **€1,500 — 1st Place Overall (SpaceXSI):** *"for the best overall AI agent"* — **TARGET #1**
  2. **€500 — Crypto Challenge (Crypto Club Vienna & Team1):** *"for the best project in the crypto space"* — **TARGET #2**
  3. *€1,000 + €500 credits — Mazed Challenge:* best voice/video call agent powered by Mazed (stay focused, don't dilute).
  4. *€1,000 — Imploa Challenge ("Beyond the Terminal"):* best shared workspace where a team and AI coding agents run a client project without a terminal (stay focused, though our GUI harness shares the "beyond the terminal" spirit).
- **Sponsors & Partners:** SpaceXSI, Mazed, Imploa AI, **Team1**, **Apify**, **Olostep**, Labyrinth Labs, Red Bull, **ABC Research**, **Daytona**, **Langfuse**, WU Ignite Ventures, *brutkasten* (media).
- **Hosts:** Muhlis Olcay (CEO mazed.ai), Abdul Basit Banbhan (SpaceXSI Community Ambassador, Cognition Ambassador, AI MSc @ JKU), Daria Rybakova (Crypto Club Vienna).

### 6 Non-Obvious Unfair Advantages

1. **Team1 (Crypto Track co-host) = Avalanche's Global Builder Network (`team1.network`)!**
   - Most crypto teams will only build for Ethereum or Solana.
   - If ChainSnitch explicitly supports **cross-chain tracing including Avalanche C-Chain (AVAX)** (e.g., ETH ↔ AVAX or THORChain/Stargate bridge), Team1 judges will immediately take notice.
   - *Critical technical gotcha:* **Etherscan API V2 does NOT include Avalanche C-Chain (`chainid=43114`) on its free tier!** Use free **Routescan (Snowtrace API)** or **AvaCloud Data API** for Avalanche C-Chain.

2. **Vienna is Europe's Capital of Open-Source Crypto Forensics — and ABC Research is an Event Sponsor!**
   - **GraphSense** — the world's flagship open-source blockchain forensics platform used by European law enforcement and researchers — was created right in Vienna (**AIT Austrian Institute of Technology**, Complexity Science Hub, spin-off **Iknaio**).
   - Supporting the open **GraphSense TagPacks** YAML standard (attribution tags with provenance) and positioning ChainSnitch as *"an open, sovereign, verifiable agent layer instead of a $100k black-box Chainalysis contract"* hits home with Vienna's Web3/research judges.

3. **Run Your Core Agent Harness on Grok Models!**
   - It is literally the *Grok Build Hackathon* hosted by SpaceXSI (€1,500 main prize), with free on-site credits for all Grok models. Powering the agentic loop with Grok API is a no-brainer.

4. **OSINT & Observability Sponsors Are in the Room:**
   - **Apify / Olostep** — perfect as a single agent tool for **off-chain OSINT** (checking address mentions across X/Twitter, Chainabuse, scam reports, ENS/GitHub), just like ZachXBT does.
   - **Langfuse** — trace every agent reasoning step, tool call, and citation. In forensics, frame this as a **"Forensic Audit Trail / Chain of Custody"**.

5. **Zero "60-Second Loading Spinner" During Judging:**
   - 90 minutes for dozens of teams means judges walk away if an agent stalls in silence.
   - Stream the investigation graph **live in real time** (SSE / WebSocket): every 1–2 seconds, new nodes, entity tags (Mixer / Bridge / CEX / OFAC), transfer edges, and agent hypotheses appear live.
   - *Hackathon Wi-Fi insurance:* add a transparent read-through cache for RPC/explorer responses so rate limits (429s) can never crash your live demo.

6. **Dual-Prize Positioning:**
   - **For €1,500 Main Prize (SpaceXSI):** *"Proof of why a domain-specific Agent Harness + spatial GUI + deterministic Evidence Graph crushes generic CLI coding agents (Claude Code / Codex) on high-stakes, zero-hallucination investigations."*
   - **For €500 Crypto Prize (Crypto Club Vienna & Team1):** *"Real cross-chain forensics (ETH / AVAX / BTC across bridges, DEXs, and mixers) on real on-chain transactions, outputting a court-ready CEX freeze dossier."*

---

## 2. Competitive Landscape: What Already Exists & How to Differentiate

Yes, AI crypto forensics tools already exist — knowing them cold gives you instant credibility with crypto judges:

### Existing Players
- **Enterprise Giants ($50k–$250k+/yr, closed black-box SaaS):**
  - **Chainalysis** — *Blockchain Intelligence Agents / Chain AI Workspace* (natural-language querying and automation over Reactor).
  - **TRM Labs** — *Ardence* + *Co-Case Agent* (tracks fund flows, pulls external sources, builds case files).
  - **Elliptic** — *Elliptic Copilot* (cross-chain investigation & SAR narrative drafting).
  - **AnChain.AI** — agentic AI AML & DeFi forensics for regulators and exchanges.
- **Self-Serve Web3 AI Tracers (closest direct analogs):**
  - **BlockSec `trace.ai`** (from the makers of MetaSleuth) — input an address/tx/incident description → AI agent traces stolen funds cross-chain and generates a report.
  - **AMLBot AI Tracer** — self-service AI tracer mapping multi-chain flows and risk labels.
  - **Recoveris** — compiles legally defensible evidence packages for asset recovery.
- **Open-Source (building blocks exist, no complete agentic workbench):**
  - **GraphSense** (Vienna) — flagship open-source clustering & **TagPacks**, but deterministic only (no LLM agent harness).
  - **FraudGraph AI** (`fraudgraph-ai/fraudgraph`) & **SENGRA** (`Precise-Goals/sengra`) — graph multi-agent fraud platforms, not specialized for cross-chain crypto forensics (bridges, Tornado Cash, EVM/AVAX/BTC).
  - **Txplain** (`txplain/txplain`) — explains single transactions, not multi-hop investigations.

### 3 Sharp Differentiation Angles (Answering "How Are You Better Than TRM / trace.ai?")
1. **Sovereignty & Auditability Over $100k Black Boxes (B2G / European Agencies):** Chainalysis and TRM are closed US cloud black boxes. European courts and national agencies face strict *data sovereignty* (cannot upload sensitive investigations to a third-party SaaS) and *explainability* requirements (algorithms and attribution sources must be auditable). ChainSnitch is an **open-source, self-hostable agentic layer built on GraphSense TagPacks and deterministic heuristics**.
2. **Interactive Human-in-the-Loop Harness ("Cursor for Forensics") vs. "One-Button Report" (`trace.ai`):** Static report generators break down on ambiguous forks (mixers, exchanges, bridges). ChainSnitch streams a live spatial graph, surfaces hypotheses with confidence scores, and lets the human investigator click any node to steer the agent (*spatial steering*).
3. **Zero-Hallucination Evidence Graph:** Every claim in the graph and exported dossier is structurally bound to a verified `evidence_id` (tx hash, block number, exact amount).

---

## 3. How Real Crypto Investigators Work (Tools, Workflows, Cases)

### Industry Tools (What to Borrow for Our UX)

| Platform | Users | Core Superpower | What We Borrow for ChainSnitch |
| :--- | :--- | :--- | :--- |
| **Chainalysis Reactor** | FBI, IRS-CI, police, top exchanges | Interactive graph, cluster collapsing, DEX/bridge unpacking, courtroom evidence | **Interactive graph + verifiable dossier** with every claim linked to a tx hash |
| **TRM Labs / Elliptic** | Banks, compliance, VASPs | Holistic cross-chain tracing, transparent risk scores & confidence levels | **Unified cross-chain graph** + explicit confidence scores per hypothesis |
| **MetaSleuth** (BlockSec) | Web3 security, hack researchers | Automated fund-flow trees, deep DeFi/smart contract parsing | **Automated DeFi unpacking** (swap/bridge semantics instead of raw hex) |
| **Breadcrumbs** | Independent sleuths, journalists | Custom visual canvas + OSINT overlays (Telegram, X, forums) directly on nodes | **Human-in-the-Loop board**: pruning branches, pinning notes, OSINT cards |
| **Arkham Intelligence** | ZachXBT, analysts, traders | Entity deanonymization (real organization/exchange names, not raw addresses) | **Entity aggregation** ("Binance Hot Wallet", "Tornado 100 ETH", "THORChain Router") |
| **GraphSense** (Vienna, OSS) | EU law enforcement, academia | Open-source clustering + open **TagPacks** (YAML with provenance) | **Open TagPacks schema** + full algorithmic transparency |

### Real Investigator Workflow (ZachXBT & Pro Forensics Loop)

1. **Triage:** Start from a victim address, exploit contract, or theft tx hash. Lock down timestamp, stolen value, and initial outflows.
2. **Clustering & Heuristics:** Criminals fragment funds across dozens of wallets (**peeling chains**, fan-out). Analysts cluster wallets using:
   - *Common Input Ownership* (UTXO/BTC co-spent inputs = same controller);
   - *Gas-funding link* (Wallet A sends 0.01 ETH gas to fresh Wallet B → same actor);
   - *Deposit address reuse* (multiple wallets feeding the same personal CEX deposit address).
3. **Taint Analysis:** Track the stolen fraction across mixed balances using **FIFO** (First-In-First-Out), **Haircut** (proportional split), or **Poison** (all outputs tainted).
4. **Cross-Chain Hopping:** Attackers swap into stablecoins/ETH on DEXs and jump chains via **THORChain**, Wormhole, Stargate, LayerZero, or Across (e.g., ETH → BTC / AVAX / Arbitrum). Investigators correlate `Deposit` on Chain A with `Mint/Release/SwapOut` on Chain B via amount (minus fee), time window, and calldata/memo.
5. **Breaking Mixers (Tornado Cash):** ZK-SNARKs break direct links, but **human operational mistakes break privacy**:
   - *Address reuse / shared gas funding* (5–12.6% linkage);
   - *Temporal & FIFO correlation* (sequential deposits/withdrawals add +15–22% linkage);
   - *Exact Gas Price / Priority Fee fingerprinting* (automated scripts reuse identical gas settings);
   - *Post-mixer consolidation* (funds must eventually reconsolidate to cash out).
6. **Cash-Out / CEX Off-Ramp & OSINT:** The ultimate goal is **proving the trail to a KYC centralized exchange (CEX) or OTC desk** so authorities can issue a freeze request and subpoena identity records, enriched with off-chain OSINT (ENS, GitHub, X/Twitter, Telegram, leaks).

### 4 Landmark Real-World Cases
- **Bitfinex Hack (2016 → 2022 arrests, Ilya Lichtenstein & Razzlekhan):** 119,756 BTC sat dormant for years; methodical tracing of tiny laundering drips through mixers and exchanges proved blockchain permanence and led to multi-billion-dollar seizures.
- **Genesis Creditor Theft ($243M, 2024 — ZachXBT):** Social engineering theft rapidly fragmented across swaps and mixers; ZachXBT fused on-chain tracing with off-chain OSINT to trigger freezes and international arrests.
- **Bybit Hack / Lazarus Group ($1.4B+, DPRK):** Textbook modern laundering — massive instant fan-out + heavy **THORChain** cross-chain ETH → BTC swaps bypassing KYC.
- **Tornado Cash & Ronin/Harmony Bridges:** Demonstrates how timing/gas/relayer heuristics combined with OFAC SDN sanctions lists expose high-confidence post-mixer trails.

> **Hero Demo Tip:** Pick **1 real, clean, publicly documented incident** (5–12 hops: exploit → DEX swap → cross-chain bridge or mixer → CEX deposit / sanctioned cluster) and let ChainSnitch unravel it live in 45 seconds — while also letting judges paste any address of their choice!

---

## 4. Academic Papers & Open-Source / API Stack

### 4 High-Impact Papers to Steal Architecture From

1. **RISKTAGGER** (`arXiv:2510.17848`) — *"Evidence-Guided LLM Agent for Post-Incident Forensic Analysis of Money Laundering in Web3"*
   - **Core Idea:** Embeds the LLM as an **evidence-constrained decision component** inside a controlled recursive tracing loop over a risk-labeled fund-flow graph, producing verifiable analyst reports. *(Direct blueprint for ChainSnitch.)*
2. **AMLGuard / Tracing the Shadows** (`arXiv:2607.18869`, ISSTA) — *"Automatic Tracking and Analysis of Crypto Money Laundering via Transaction Semantic Analysis"*
   - **Core Idea:** Translates complex DeFi calls into **DeFi Semantic Units (DSUs)** (swap, bridge, mix) using static rules + RAG/LLM reasoning so tracing doesn't break on smart contracts.
3. **ABCTracer** (`arXiv:2504.01822`) — *"Track and Trace: Automatically Uncovering Cross-chain Transactions in the Multi-blockchain Ecosystems"*
   - **Core Idea:** Automated bi-directional cross-chain tracing by mining bridge event logs (chain IDs, destination addresses, tokens, time windows).
4. **Tornado Cash Deanonymization Studies** (Address Reuse, Gas-Price Fingerprinting, Relayer & FIFO Temporal Matching)
   - **Core Idea:** A clean ~1-hour Python module scoring candidate `Deposit → Withdrawal` pairs by time delta Δt, gas fingerprint, and FIFO ordering delivers genuine scientific depth in a live demo.

### Open-Source Repos, MCPs & Public Label Datasets

- **Open-Source Tools & Skills:**
  - `graphsense/graphsense-*` — Vienna open-source crypto analytics platform (MIT).
  - `graphsense/graphsense-tagpacks` — curated YAML attribution packs (exchanges, mixers, darknet markets, scammers).
  - `slowmist/misttrack-skills` — SlowMist's open-source AML skills for AI agents.
  - `manteclaw/mcp-server-onchain-forensics` — open-source MCP server for on-chain forensics (path tracking, clustering, mixer detection).
  - `mcp.etherscan.io` — official Etherscan MCP server (50+ chains).
  - `citp/BlockSci` — Princeton's high-speed C++/Python UTXO research engine.
- **Free Attribution Datasets (load locally into SQLite/DuckDB in 5 minutes):**
  - `0xB10C/ofac-sanctioned-digital-currency-addresses` — OFAC SDN crypto addresses (BTC, ETH, USDT, etc.).
  - `ultrasoundmoney/ofac-ethereum-addresses` — OFAC Ethereum list (Tornado Cash, Lazarus).
  - `brianleect/etherscan-labels` — public EVM address name tags (exchanges, bridges, routers, exploiters).

### Fast, Free-Friendly API Stack for a 6-Hour Build
- **EVM (Ethereum, Arbitrum, Base, Optimism, Polygon):** Etherscan API V2 (free: 3 req/sec, 100k/day) or Alchemy / Blockscout API.
- **Avalanche C-Chain (for Team1!):** **Routescan / Snowtrace API** or **AvaCloud Data API** (free — Etherscan V2 `chainid=43114` is paid only).
- **Cross-Chain Native Swaps (ETH ↔ BTC ↔ AVAX):** **THORChain Midgard API** (completely open & free; returns inbound + outbound swap txs in one JSON).
- **Cross-Chain Bridges (EVM ↔ EVM):** LI.FI / Socket / Wormholescan / LayerZero Scan public APIs.
- **Bitcoin (UTXO):** `mempool.space/api` or Blockstream API (free, keyless).
- **Off-Chain OSINT:** Olostep / Apify (on-site sponsor credits!).

---

## 5. Why ChainSnitch Beats Claude Code / Codex (The Winning Formula)

SpaceXSI judges will ask: *"Why not just attach Etherscan MCP to Claude Code or Grok Build CLI?"* Here is your engineering answer baked into the product:

| Generic Coding Agent (Claude Code / Codex) | **ChainSnitch (Forensic Agent Harness + GUI)** |
| :--- | :--- |
| **1. Hallucinated hashes & links.** One fabricated tx invalidates an investigation. | **Deterministic Evidence Graph (Zero-Hallucination):** The LLM cannot invent facts; every node/edge comes from deterministic tools with a verified `evidence_id` (tx hash, block, amount). |
| **2. Context window explosion.** Exchange/pool wallets have 50,000+ txs; raw JSON blows up context and tokens. | **Semantic Compression & Sink Pruning:** Tool layer collapses DeFi/bridges into *Semantic Units* (AMLGuard-style) and automatically halts traversal at CEX/DEX liquidity sinks. |
| **3. Linear terminal chat.** Impossible to reason about 30 branching wallets across 3 blockchains in markdown. | **Live Spatial Investigation Graph (GUI):** Real-time interactive graph (React Flow / Cytoscape) renders flows, chains, timelines, and risk badges as the agent works. |
| **4. No forensic primitives.** Generic agents don't compute FIFO taint or mixer/bridge correlations. | **Built-in Deterministic Forensic Tools:** `trace_taint(fifo/haircut)`, `resolve_crosschain_bridge()`, `score_mixer_candidates(timing+gas+fifo)`, `match_tagpacks_ofac()`, `osint_enrich()`. |
| **5. Clunky Human-in-the-Loop.** Typing hex addresses into a chat prompt is painful. | **Spatial Steering:** Click any node on the canvas → *"Trace this bridge exit"*, *"Prune as CEX sink"*, *"Run OSINT & generate Binance freeze request"*. |

### ChainSnitch Architecture (Built for a 6-Hour Sprint)

```mermaid
flowchart LR
    U["Investigator (Human-in-the-Loop GUI)"] <-->|"Spatial Steering + Live Graph Stream"| H["Agent Harness (Grok API + State Machine)"]
    H -->|"Structured Tool Calls"| T["Deterministic Forensics Engine"]
    T --> D1["Multi-Chain Fetchers (ETH / AVAX / BTC)"]
    T --> D2["Cross-Chain Resolvers (THORChain Midgard / Wormhole / LayerZero)"]
    T --> D3["Heuristics (Taint, Peel Chains, Mixer Timing/Gas)"]
    T --> D4["Local Attribution DB (GraphSense TagPacks + OFAC + Labels)"]
    T --> D5["Off-Chain OSINT (Olostep / Apify)"]
    T -->|"Verified Nodes & Edges Only"| G[("Evidence Graph Store + Langfuse Audit")]
    G -->|"Live SSE Updates + Court-Ready Dossier"| U
```

### 2-Minute Winning Live Demo Script (Zero Slides!)
- **0:00–0:20 (Hook + Input):** *"Tracing cross-chain laundering today takes weeks in $100k black-box tools, while Claude Code hallucinates and drowns in raw JSON. Here is a real exploit — we paste 1 tx hash."*
- **0:20–1:05 (Live Agentic Magic):** Grok-powered harness runs live: graph expands in real time → detects peeling chain → unpacks DEX swap → crosses a bridge (ETH → AVAX or BTC via THORChain!) → hits a mixer and ranks exit candidates using timing/gas heuristics → flags OFAC/TagPacks hits in red.
- **1:05–1:35 (Human-in-the-Loop Wow Moment):** Click a node directly on the graph → **"Investigate branch + Run OSINT"** → agent prunes exchange noise, follows the clean branch to the final CEX cash-out deposit, and surfaces an off-chain OSINT hit.
- **1:35–2:00 (Verifiable Output):** Click **"Export Verifiable Case Dossier"** → instant structured report with clickable tx hash proofs, ready-to-send CEX freeze request template, and Langfuse audit trail. *"Zero hallucinated hashes. Court-ready evidence in 90 seconds."*

---

## 6. Simple Step-by-Step Plan (Pick 1 Step at a Time)

Each step includes a **short ready-to-use agent prompt** so you can deep-dive one module at a time.

### Step 1. Learn Real Crypto Forensics Fundamentals
*Goal:* Master UTXO vs. Account tracing, taint, peeling chains, bridges, mixers, and CEX off-ramps so you can answer any judge question effortlessly.
> **Agent Prompt:**
> `Explain real-world crypto money laundering and forensics mechanics to me as a builder: EVM vs UTXO tracing, peeling chains, taint analysis (FIFO/Haircut/Poison), cross-chain bridges (THORChain, Wormhole, LayerZero), and mixer deanonymization (Tornado Cash). Include 3 real cases showing the exact operational mistakes that caught the culprits, plus 10 sharp Q&As for technical hackathon judges.`

### Step 2. Extract Actionable Algorithms from 4 Key Papers
*Goal:* Pull concrete data structures and heuristics from **RISKTAGGER**, **AMLGuard**, **ABCTracer**, and Tornado Cash studies that we can code in 1–2 hours.
> **Agent Prompt:**
> `Deep-dive 4 papers: RISKTAGGER (arXiv:2510.17848), AMLGuard / Tracing the Shadows (arXiv:2607.18869), ABCTracer (arXiv:2504.01822), and Tornado Cash deanonymization heuristics (FIFO, timing, gas price, relayer). For each, extract: (1) core architectural idea, (2) concrete data structures/algorithms, and (3) what can realistically be implemented in Python in 1 hour at a hackathon.`

### Step 3. Benchmark Competitor UX (Chainalysis, TRM Ardence, trace.ai, Breadcrumbs, GraphSense)
*Goal:* Design a GUI that looks like a flagship forensic workbench rather than a generic chat + React Flow demo.
> **Agent Prompt:**
> `Analyze the UX/UI of Chainalysis Reactor, TRM Ardence, BlockSec trace.ai, MetaSleuth, Breadcrumbs, Arkham, and GraphSense. Define the 7 must-have UI elements for ChainSnitch's GUI harness (screen layout, visual encoding for nodes/edges/risk, evidence drawer, and node-click human-in-the-loop actions) optimized for a jaw-dropping 2-minute live demo.`

### Step 4. Pick the "Hero" Real-World On-Chain Demo Case
*Goal:* Select 1–2 real public incidents (ideally involving ETH ↔ AVAX for Team1 or ETH → THORChain → BTC / Tornado Cash → CEX) as our live benchmark.
> **Agent Prompt:**
> `Find 3 real public crypto incidents (hacks, exploits, or scams with verified addresses and tx hashes) ideal for a 2-minute live cross-chain tracing demo. Include at least 1 case touching Avalanche C-Chain (for sponsor Team1) or THORChain/Tornado Cash, with a clean 5–10 hop trail ending at a known exchange or sanctioned entity. Verify the actual hashes and addresses.`

### Step 5. Specify & Verify Free APIs + Local Attribution DB
*Goal:* Lock down exact endpoints, rate limits, and caching for Etherscan V2, Routescan/AvaCloud (AVAX), THORChain Midgard, Mempool.space, bridge APIs, plus local GraphSense TagPacks + OFAC SQLite ingestion.
> **Agent Prompt:**
> `Write a complete technical spec for ChainSnitch's free API and dataset stack: Etherscan V2 (ETH/L2), Routescan/AvaCloud (Avalanche C-Chain), THORChain Midgard API, Mempool.space (BTC), Wormhole/LayerZero bridge APIs, plus a loader plan for GraphSense TagPacks (YAML), OFAC SDN, and Etherscan Labels into local SQLite. Include exact endpoint URLs, rate limits, and a read-through caching layer.`

### Step 6. Design the Zero-Hallucination Agent Harness (Grok API)
*Goal:* Define the state machine, Evidence Graph JSON schema, 8–10 deterministic forensic tools, sink-pruning rules, human-in-the-loop interrupt protocol, and SSE event stream.
> **Agent Prompt:**
> `Design ChainSnitch's Agent Harness on top of the Grok API (OpenAI-compatible tool calling): specify the Evidence Graph JSON schema (nodes, edges, evidence_ids, hypotheses, confidence), 8–10 deterministic forensic tool definitions, automatic sink-pruning rules, GUI human-in-the-loop steering protocol, and SSE streaming event schema. Ensure hallucinated tx hashes or amounts are architecturally impossible.`

### Step 7. Spec the 4 Core Forensic Heuristic Modules
*Goal:* Write crisp Python specs/pseudocode for FIFO taint, cross-chain bridge matching, mixer timing/gas scoring, and OSINT enrichment (<2s execution).
> **Agent Prompt:**
> `Write clear specifications and Python pseudocode for 4 deterministic ChainSnitch forensic modules: (1) FIFO/Haircut Taint Propagation, (2) Cross-Chain Bridge Matcher (THORChain Midgard + EVM bridges), (3) Mixer Heuristic Scorer (time delta, gas price match, address reuse, FIFO candidate ranking with confidence score), and (4) Off-Chain OSINT Enricher (via Apify/Olostep). Keep everything simple and fast (<2s per call).`

### Step 8. Split Roles for 2 Developers & Plan the 6-Hour Sprint
*Goal:* Create an hour-by-hour execution plan for `12:00–18:00` with a frozen API contract in Hour 1, working MVP by `15:30`, polish until `17:15`, and hard code freeze at `17:30`.
> **Agent Prompt:**
> `Create a strict hour-by-hour 6-hour hackathon build plan (12:00–18:00) for 2 developers building ChainSnitch. Split ownership cleanly (Backend/Forensics/Grok Harness vs Frontend Interactive Graph GUI/Dossier), define the Hour-1 API contract, set an MVP checkpoint at 15:30, wow-features for 16:00–17:15, code freeze at 17:30, and a fallback plan for Wi-Fi or API rate-limit failures.`

### Step 9. Design the "Court-Ready Case Dossier" & Langfuse Audit Trail
*Goal:* Make the exported investigation artifact feel immediately like a B2G/B2B enterprise product.
> **Agent Prompt:**
> `Design ChainSnitch's exported "Verifiable Forensic Case Dossier" (Markdown/HTML/PDF + JSON graph): executive summary, visual fund-flow timeline, cross-chain evidence table with clickable tx hash proofs, OFAC/TagPacks risk breakdown, ready-to-send "Law Enforcement / CEX Freeze Request" template, and an agent audit trail section linked to Langfuse traces.`

### Step 10. Nail the 2-Minute Live Demo & Tough Judge Q&A
*Goal:* Rehearse every second of the no-slides live demo and prepare crisp 15-second answers to the hardest questions from both SpaceXSI and crypto judges.
> **Agent Prompt:**
> `Write a second-by-second 2-minute no-slides live demo script for ChainSnitch at Grok Build Hackathon Vienna tailored to win both SpaceXSI (€1,500 best agent) and Crypto Club Vienna / Team1 (€500 best crypto). Include 10 tough judge questions ("why not Claude Code?", "how are you better than TRM Ardence / BlockSec trace.ai?", "what about Monero?", "where do labels come from?", "how do you prevent hallucinations?") with sharp 15–20 second answers.`
