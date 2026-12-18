"""Pydantic v2 models mirroring contract/types.ts 1:1."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EvmChainId = Literal[1, 43114]
ChainId = Literal[1, 43114, "btc"]
NodeRole = Literal["seed", "suspect", "hop", "exchange", "bridge", "mixer", "unknown"]
NodeStatus = Literal["open", "pruned", "done"]
EdgeKind = Literal["fact", "hypothesis"]
EvidenceKind = Literal["transfer", "swap", "balance", "label", "page"]
CaseStatus = Literal["running", "waiting", "done", "stopped", "error"]
SteerAction = Literal["message", "deep_dive", "prune", "pin", "answer", "stop"]


class GraphNode(BaseModel):
    id: str
    chain: ChainId
    address: str
    label: str | None = None
    label_source: str | None = None
    label_tags: list[str] | None = None
    role: NodeRole = "unknown"
    status: NodeStatus = "open"
    pinned: bool | None = None
    note: str | None = None


class GraphEdge(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    from_: str = Field(alias="from")
    to: str
    chain: ChainId
    target_chain: ChainId | None = None
    tx_hash: str | None = None
    target_tx_hash: str | None = None
    block: int | None = None
    timestamp: str | None = None
    asset: str | None = None
    amount_wei: str | None = None
    amount: str | None = None
    kind: EdgeKind
    reason: str | None = None
    ev_ids: list[str] = Field(default_factory=list)
    note: str | None = None


class UpsertNodeOp(BaseModel):
    op: Literal["upsert_node"] = "upsert_node"
    node: GraphNode


class UpsertEdgeOp(BaseModel):
    op: Literal["upsert_edge"] = "upsert_edge"
    edge: GraphEdge


class RemoveNodeOp(BaseModel):
    op: Literal["remove_node"] = "remove_node"
    id: str


class RemoveEdgeOp(BaseModel):
    op: Literal["remove_edge"] = "remove_edge"
    id: str


GraphOp = UpsertNodeOp | UpsertEdgeOp | RemoveNodeOp | RemoveEdgeOp


class EvidenceSource(BaseModel):
    url: str
    fetched_at: str
    sha256: str | None = None


class Evidence(BaseModel):
    ev_id: str
    kind: EvidenceKind
    chain: ChainId
    title: str
    summary: dict[str, str | int | float | bool | None]
    sources: list[EvidenceSource] = Field(default_factory=list)
    raw: Any = None


class EvidenceRef(BaseModel):
    ev_id: str
    kind: EvidenceKind
    chain: ChainId
    title: str


class CitationCheck(BaseModel):
    ev_id: str
    ok: bool


class ReportData(BaseModel):
    markdown: str
    citations: list[CitationCheck] = Field(default_factory=list)


class QuestionData(BaseModel):
    question_id: str
    text: str
    options: list[str] | None = None


class SteerRequest(BaseModel):
    action: SteerAction
    node_id: str | None = None
    edge_id: str | None = None
    ev_id: str | None = None
    question_id: str | None = None
    text: str | None = None


class CaseEvent(BaseModel):
    seq: int
    t_ms: int
    case_id: str
    type: Literal[
        "case_started",
        "thought",
        "tool_call",
        "tool_result",
        "evidence",
        "graph_patch",
        "steer",
        "question",
        "report",
        "case_finished",
        "error",
    ]
    data: dict[str, Any]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    grok_configured: bool
    model: str
    native_tools: list[str]
    labels_count: int


class PresetCase(BaseModel):
    id: str
    title: str
    subtitle: str
    chain: EvmChainId
    tx_hash: str
    default_goal: str
    tags: list[str] = Field(default_factory=list)


class ReplayInfo(BaseModel):
    name: str
    title: str
    chain: EvmChainId
    seed_tx: str
    recorded_at: str
    model: str
    steps: int


class CreateCase(BaseModel):
    chain: EvmChainId
    tx_hash: str | None = None
    address: str | None = None
    goal: str | None = None


class CaseCreated(BaseModel):
    case_id: str


class CaseSummary(BaseModel):
    case_id: str
    chain: EvmChainId
    seed_tx: str | None = None
    seed_address: str | None = None
    goal: str
    status: CaseStatus
    nodes_count: int
    edges_count: int
    evidence_count: int


class CaseSnapshot(BaseModel):
    case_id: str
    chain: EvmChainId
    seed_tx: str | None = None
    seed_address: str | None = None
    goal: str
    model: str
    mode: Literal["live", "replay"]
    status: CaseStatus
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    evidence: list[EvidenceRef]
    events: list[CaseEvent]
    report: ReportData | None = None
    pending_question: QuestionData | None = None


class DossierExport(BaseModel):
    case_id: str
    chain: EvmChainId
    seed_tx: str | None = None
    seed_address: str | None = None
    generated_at: str
    markdown: str
    freeze_request: str
    citations: list[CitationCheck]
    evidence_count: int
