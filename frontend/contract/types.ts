// ChainSnitch event contract: backend -> UI over SSE, and UI -> backend over HTTP.
// Copy this file into the frontend as-is. The backend mirrors it with Pydantic models.
// Amounts in base units (wei / satoshis) are decimal strings: JSON numbers lose precision above 2^53.

export type EvmChainId = 1 | 43114; // Ethereum, Avalanche C-Chain
export type ChainId = EvmChainId | "btc"; // EVM chains + Bitcoin (for verified cross-chain swaps)

// ---------- graph ----------

export interface GraphNode {
  id: string;                 // "<chain>:<address>", e.g. "1:0x9fae…533f" or "btc:bc1q…"
  chain: ChainId;
  address: string;
  label?: string;             // e.g. "Ronin Bridge Exploiter"
  label_source?: string;      // provenance URL or dataset name
  label_tags?: string[];      // e.g. ["ofac-sanctioned", "exploiter"]
  role: "seed" | "suspect" | "hop" | "exchange" | "bridge" | "mixer" | "unknown";
  status: "open" | "pruned" | "done";
  pinned?: boolean;           // true when investigator pinned this node for the dossier
  note?: string;              // Grok's short note, shown on hover
}

export interface GraphEdge {
  id: string;                 // "<ev_id>" for evidence-backed edges, unique otherwise
  from: string;               // GraphNode.id
  to: string;                 // GraphNode.id
  chain: ChainId;
  target_chain?: ChainId;     // set on cross-chain swap edges (e.g. 1 -> "btc")
  // Evidence-backed fields below come strictly from the stored record.
  // They are absent on an edge Grok drew without one (ev_ids empty).
  tx_hash?: string;
  target_tx_hash?: string;    // destination txid on cross-chain swap edges
  block?: number;
  timestamp?: string;         // ISO 8601, UTC
  asset?: string;             // "ETH", "AVAX", "BTC", or "ETH -> BTC"
  amount_wei?: string;        // exact integer in smallest unit (wei for EVM, sat for BTC)
  amount?: string;            // display string, e.g. "500 ETH" or "0.069 ETH -> 221,535 sat"
  kind: "fact" | "hypothesis"; // UI: solid vs dashed
  reason?: "mixed_funds" | "unknown_balance" | "unverified_link" | string;
  ev_ids: string[];           // empty => Grok drew it without a record: UI renders it grey
  note?: string;
}

// graph_patch always carries complete objects. Grok never sends them: it calls
// update_graph with an ev_id, and the backend copies addresses, hash, block,
// time and amount from that evidence record (see docs/backend.md).
export type GraphOp =
  | { op: "upsert_node"; node: GraphNode }
  | { op: "upsert_edge"; edge: GraphEdge }
  | { op: "remove_node"; id: string }
  | { op: "remove_edge"; id: string };

// ---------- evidence ----------

export interface EvidenceSource {
  url: string;
  fetched_at: string;         // ISO 8601, UTC
  sha256?: string;
}

export interface Evidence {
  ev_id: string;              // "EV-01", assigned by the backend, never by Grok
  kind: "transfer" | "swap" | "balance" | "label" | "page";
  chain: ChainId;
  title: string;              // one line for the inspector header
  summary: Record<string, string | number | boolean | null>; // human-readable key facts
  sources: EvidenceSource[];
  raw: unknown;               // original API responses, untouched
}

export interface CitationCheck {
  ev_id: string;
  ok: boolean;
}

export interface ReportData {
  markdown: string;
  citations: CitationCheck[];
}

export interface QuestionData {
  question_id: string;
  text: string;
  options?: string[];
}

// ---------- SSE events ----------

interface Base<T extends string, D> {
  seq: number;                // strictly increasing per case (also sent as SSE `id:`)
  t_ms: number;               // ms since case start, used for replay pacing
  case_id: string;
  type: T;
  data: D;
}

export type CaseEvent =
  | Base<"case_started", { chain: EvmChainId; seed: { tx_hash?: string; address?: string }; goal: string; model: string; mode: "live" | "replay" }>
  | Base<"thought", { step: number; text: string }>
  | Base<"tool_call", { step: number; call_id: string; tool: string; args: Record<string, unknown>; origin?: "client" | "server" }>
  | Base<"tool_result", { step: number; call_id: string; tool: string; ok: boolean; summary: string; ev_ids: string[]; error?: string }>
  | Base<"evidence", Evidence>
  | Base<"graph_patch", { step: number; actor: "agent" | "investigator"; ops: GraphOp[] }>
  | Base<"steer", SteerRequest>
  | Base<"question", QuestionData>
  | Base<"report", ReportData>
  | Base<"case_finished", { status: "done" | "stopped" | "error"; steps: number; duration_ms: number; tokens?: number; cost_usd?: number }>
  | Base<"error", { message: string; recoverable: boolean }>;

// ---------- HTTP ----------

// GET  /api/health                        service status & config -> HealthResponse
// GET  /api/presets                       1-click demo cases      -> PresetCase[]
// POST /api/cases                         body CreateCase         -> { case_id } (201)
// GET  /api/cases                         saved/active cases      -> CaseSummary[]
// GET  /api/cases/{id}                    full snapshot           -> CaseSnapshot
// GET  /api/cases/{id}/stream             SSE: past then live     (id: <seq>, event: <type>, data: CaseEvent)
//                                         supports Last-Event-ID header and ?after_seq=<n>
// GET  /api/cases/{id}/evidence/{ev_id}   one record with raw     -> Evidence
// POST /api/cases/{id}/steer              body SteerRequest       -> { ok: true } (202), echoed as "steer"
// GET  /api/cases/{id}/dossier            exportable dossier      -> DossierExport
// GET  /api/replays                       recorded runs metadata  -> ReplayInfo[]
// GET  /api/replays/{name}                recorded event list     -> CaseEvent[]

export interface HealthResponse {
  status: "ok";
  grok_configured: boolean;
  model: string;
  native_tools: string[];     // e.g. ["web_search", "x_search", "code_execution"]
  labels_count: number;
}

export interface PresetCase {
  id: string;
  title: string;
  subtitle: string;
  chain: EvmChainId;
  tx_hash: string;
  default_goal: string;
  tags: string[];
}

export interface ReplayInfo {
  name: string;               // file name in recordings/, e.g. "ronin"
  title: string;
  chain: EvmChainId;
  seed_tx: string;
  recorded_at: string;        // ISO 8601
  model: string;
  steps: number;
}

export interface CreateCase {
  chain: EvmChainId;
  tx_hash?: string;           // provide tx_hash OR address
  address?: string;           // 0x-prefixed EVM address for wallet-seeded investigations
  goal?: string;
}

export interface SteerRequest {
  action: "message" | "deep_dive" | "prune" | "pin" | "answer" | "stop";
  node_id?: string;
  edge_id?: string;
  ev_id?: string;
  question_id?: string;
  text?: string;
}

export interface CaseSummary {
  case_id: string;
  chain: EvmChainId;
  seed_tx?: string;
  seed_address?: string;
  goal: string;
  status: "running" | "waiting" | "done" | "stopped" | "error";
  nodes_count: number;
  edges_count: number;
  evidence_count: number;
}

export interface CaseSnapshot {
  case_id: string;
  chain: EvmChainId;
  seed_tx?: string;
  seed_address?: string;
  goal: string;
  model: string;
  mode: "live" | "replay";
  status: "running" | "waiting" | "done" | "stopped" | "error";
  nodes: GraphNode[];
  edges: GraphEdge[];
  evidence: Pick<Evidence, "ev_id" | "kind" | "chain" | "title">[];
  events: CaseEvent[];
  report?: ReportData;
  pending_question?: QuestionData;
}

export interface DossierExport {
  case_id: string;
  chain: EvmChainId;
  seed_tx?: string;
  seed_address?: string;
  generated_at: string;       // ISO 8601, UTC
  markdown: string;
  freeze_request: string;
  citations: CitationCheck[];
  evidence_count: number;
}
