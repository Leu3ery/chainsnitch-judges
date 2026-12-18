# ChainSnitch event contract

The backend runs one hybrid Grok agent loop and streams everything it does as events. The UI only renders events. It never needs to know how the agent works.

- [`types.ts`](types.ts) is the source of truth. Copy it into the frontend as-is.
- [`ronin_events.json`](ronin_events.json) is a hand-assembled example stream for building the UI before connecting to live Grok. Every transaction, amount, balance and raw response in it is a real Routescan capture (Ronin exploit, Ethereum). Recordings of real runs live in `recordings/` and are served via `GET /api/replays`.

## Quick frontend integration

1. Start screen: call `GET /api/presets` for 1-click live demo cases (Ronin ETH, Stars Arena Avalanche, THORChain ETH → BTC) and `GET /api/replays` for recorded runs.
2. Live case: `POST /api/cases` with `{ chain, tx_hash?, address?, goal? }` (provide `tx_hash` OR `address`) → returns `201 { case_id }`.
3. Open SSE: `new EventSource("/api/cases/" + case_id + "/stream")`. Every frame has `id: <seq>`, `event: <type>`, `data: <CaseEvent JSON>`.
   - Deduplicate incoming events by `seq` on the client (the backend also respects `Last-Event-ID` and `?after_seq=<n>` on reconnect).
   - On page reload (`F5`), fetch `GET /api/cases/{id}` (`CaseSnapshot`) to restore `nodes`, `edges`, `events`, `report` (with `citations`) and any `pending_question`, then open `/stream?after_seq=<last_seq>` if `status` is `"running"` or `"waiting"`.
4. Inspector: clicking any edge or `[EV-xx]` chip opens the stored `Evidence` (from the `evidence` event cache or `GET /api/cases/{id}/evidence/{ev_id}`).
5. Dossier export: `GET /api/cases/{id}/dossier` returns the compiled Markdown dossier + ready-to-send CEX freeze request template.

## Event flow

```
case_started
  tool_call(inspect_tx) → evidence* → tool_result                (seed ingest: backend, before Grok)
  thought → tool_call → evidence* → tool_result                  (Grok reads chain data / X / web / Python)
  thought → tool_call(update_graph) → graph_patch                (Grok draws facts & hypotheses)
  tool_call(ask_investigator) → question → steer → tool_result   (investigator answers or clicks)
  …repeat…
report → case_finished
```

Server-side Grok native tools (`web_search`, `x_search`, `code_execution`) emit the exact same `tool_call` (with `origin: "server"`), `evidence` (`kind: "page"`), and `tool_result` events, so the UI renders them with zero extra event types.

| Event | UI |
|---|---|
| `thought` | Agent log, left panel. Show step reasoning as it arrives. |
| `tool_call` / `tool_result` | Compact log row: tool name (badge `X` / `Web` / `Python` when `origin === "server"`), one-line `summary`, `ev_ids` as clickable chips. |
| `evidence` | Store by `ev_id`. The inspector opens it on chip or edge click: `title`, `summary` table, `raw` JSON, source links. |
| `graph_patch` | Apply `ops` in order to React Flow (`upsert_node` always precedes `upsert_edge`). Animate new nodes and edges. |
| `question` | Show `options` as buttons. Clicking an option ALWAYS sends `POST /steer` with `{ action: "answer", question_id, text: option }`. |
| `steer` | Log row marked as the investigator. |
| `report` | Markdown panel. Render `[EV-xx]` as chips that open the inspector; highlight any citation where `ok === false`. |
| `case_finished` | Stop spinners. Show status, steps, duration, tokens and cost. |
| `error` | Inline warning/error banner (`recoverable: false` stops spinners). |

## Graph rendering rules

- Edge `kind: "fact"` → solid. `kind: "hypothesis"` → dashed, with `reason` as a badge (`mixed_funds`, `unknown_balance`).
- Edge with empty `ev_ids` → grey. Grok drew it without a record, so it has no amount or hash.
- Cross-chain edge (`target_chain` present, e.g. `1` → `"btc"`) → highlight as cross-chain bridge/swap.
- Edge label: `amount`. Hover: `timestamp`, `tx_hash`, `note`.
- Node label: `label` if present, else the short address. Show `label_tags` (e.g. red badge for `ofac-sanctioned`). `role: "seed"` gets an accent. `status: "pruned"` is faded, not removed. `pinned: true` shows a pin badge.
- Two edges can join the same pair of nodes (EV-01 and EV-03). Keep both with distinct curvature/offsets.

## Who writes what

`graph_patch` always carries complete nodes and edges. Grok never sends amounts or hashes. It calls `update_graph` with short ops such as `{"op": "link", "ev_id": "EV-03", "kind": "hypothesis", "reason": "mixed_funds"}`. The backend copies addresses, hash, block, time and amount from the stored evidence record and emits `upsert_node` before `upsert_edge`. See [docs/backend.md](../docs/backend.md#update_graph).

## Steering from the graph

- Node context menu → `POST /api/cases/{id}/steer` with `{"action": "deep_dive" | "prune" | "pin", "node_id": "..."}`.
  - `prune` and `pin` immediately emit a `graph_patch` (`actor: "investigator"`) so the UI reacts instantaneously, and also queue the instruction for Grok's next turn.
- Question button click → `{"action": "answer", "question_id": "...", "text": "<clicked option>"}`.
- Free text instruction → `{"action": "message", "text": "..."}`.
- Stop button → `{"action": "stop"}`.

## Recorded cases (single replay path)

`GET /api/replays` lists saved runs (`ReplayInfo[]`). `GET /api/replays/{name}` returns the full `CaseEvent[]` array.

In the UI, opening a recorded case fetches `GET /api/replays/{name}` and feeds the events through the **exact same event reducer** as live SSE, paced locally by `t_ms` (so 1× / 2× / 4× / Pause / Step controls work smoothly in the browser with a visible `"Recorded run"` badge).

## Conventions

- `node.id` is `"<chain>:<address>"`. EVM addresses are lowercase (`1:0x9fae…`); BTC addresses keep their exact encoding (`btc:bc1q…`).
- An evidence-backed edge's `id` is its `ev_id`.
- `amount_wei` holds exact integers in smallest base units (wei for EVM, satoshis for BTC) as decimal strings. Use `amount` for display.
- `ev_id` values (`EV-01`, `EV-02`, …) are assigned by the backend, one per fetched record. Grok cites them and never invents them.
- `t_ms` is milliseconds from case start.
