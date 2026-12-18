"""Case state, immutable evidence registry, graph reducer, SSE pub-sub & JSONL storage."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from backend.forensics.evidence import (
    evm_address,
    format_sat,
    normalize_node_id,
    parse_node_id,
    short_address,
)
from backend.forensics.labels import AttributionStore
from backend.forensics.routescan import EnrichedTransfer
from backend.forensics.swaps import VerifiedSwap
from backend.models import (
    CaseEvent,
    CaseSnapshot,
    CaseStatus,
    CaseSummary,
    Evidence,
    EvidenceRef,
    EvidenceSource,
    EvmChainId,
    GraphEdge,
    GraphNode,
    GraphOp,
    QuestionData,
    RemoveEdgeOp,
    RemoveNodeOp,
    ReportData,
    SteerRequest,
    UpsertEdgeOp,
    UpsertNodeOp,
)


class CaseStore:
    """In-memory case state backed by append-only JSONL and live SSE subscribers."""

    def __init__(
        self,
        case_id: str,
        chain: EvmChainId,
        seed_tx: str | None = None,
        goal: str = "",
        model: str = "",
        *,
        seed_address: str | None = None,
        mode: str = "live",
        labels: AttributionStore,
        jsonl_path: Path | None = None,
    ):
        if not seed_tx and not seed_address:
            raise ValueError("CaseStore requires seed_tx or seed_address")
        self.case_id = case_id
        self.chain: EvmChainId = chain
        self.seed_tx = seed_tx
        self.seed_address = seed_address
        self.goal = goal
        self.model = model
        self.mode = mode
        self.labels = labels
        self.jsonl_path = jsonl_path

        self.status: CaseStatus = "running"
        self.nodes: dict[str, GraphNode] = {}
        self.edges: dict[str, GraphEdge] = {}
        self.evidences: dict[str, Evidence] = {}
        self._dedup_to_ev: dict[str, str] = {}
        self._transfer_meta: dict[str, dict[str, Any]] = {}
        self.events: list[CaseEvent] = []
        self.report: ReportData | None = None
        self.pending_question: QuestionData | None = None

        self._started_monotonic = time.monotonic()
        self._seq = 0
        self._draw_counter = 0
        self._subscribers: set[asyncio.Queue[CaseEvent | None]] = set()
        self._steer_queue: asyncio.Queue[SteerRequest] = asyncio.Queue()
        self._stop_requested = False

        if self.jsonl_path is not None:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self._started_monotonic) * 1000)

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    def emit(self, event_type: str, data: dict[str, Any], *, t_ms: int | None = None) -> CaseEvent:
        self._seq += 1
        ev = CaseEvent(
            seq=self._seq,
            t_ms=self.elapsed_ms if t_ms is None else t_ms,
            case_id=self.case_id,
            type=event_type,  # type: ignore[arg-type]
            data=data,
        )
        self.events.append(ev)
        if self.jsonl_path is not None:
            with self.jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(ev.model_dump_json(by_alias=True, exclude_none=True) + "\n")
        for q in list(self._subscribers):
            q.put_nowait(ev)
        return ev

    def close_streams(self) -> None:
        for q in list(self._subscribers):
            q.put_nowait(None)

    def subscribe(self) -> asyncio.Queue[CaseEvent | None]:
        q: asyncio.Queue[CaseEvent | None] = asyncio.Queue()
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[CaseEvent | None]) -> None:
        self._subscribers.discard(q)

    def _next_ev_id(self) -> str:
        return f"EV-{len(self.evidences) + 1:02d}"

    def record_transfer(self, enriched: EnrichedTransfer) -> tuple[Evidence, bool]:
        """Record an immutable transfer evidence item. Returns (evidence, is_new)."""
        t = enriched.transfer
        existing_id = self._dedup_to_ev.get(t.dedup_key)
        if existing_id is not None:
            return self.evidences[existing_id], False

        ev_id = self._next_ev_id()
        title_prefix = "[ERC-20] " if t.is_erc20 else ("[internal] " if t.internal_row is not None else "")
        title = f"{title_prefix}{t.amount_display} {short_address(t.sender)} → {short_address(t.recipient)}"
        summary: dict[str, str | int | float | bool | None] = {
            "tx_hash": t.tx_hash,
            "block": t.block,
            "tx_index": t.tx_index,
            "timestamp": t.timestamp,
            "from": t.sender,
            "to": t.recipient,
            "asset": t.asset,
            "amount": t.amount_display,
            "amount_wei": str(t.amount_wei),
            "internal_row": t.internal_row,
            "recipient_opening_balance_wei": (
                None if enriched.opening_balance_wei is None else str(enriched.opening_balance_wei)
            ),
        }
        if t.is_erc20:
            summary["token_contract"] = t.token_contract
            summary["token_decimals"] = t.token_decimals
        ev = Evidence(
            ev_id=ev_id,
            kind="transfer",
            chain=t.chain,  # type: ignore[arg-type]
            title=title,
            summary=summary,
            sources=[EvidenceSource(**s) for s in enriched.sources],
            raw=enriched.raw,
        )
        self.evidences[ev_id] = ev
        self._dedup_to_ev[t.dedup_key] = ev_id
        self._transfer_meta[ev_id] = {
            "kind": "transfer",
            "from_node": normalize_node_id(t.chain, t.sender),
            "to_node": normalize_node_id(t.chain, t.recipient),
            "chain": t.chain,
            "target_chain": None,
            "tx_hash": t.tx_hash,
            "target_tx_hash": None,
            "block": t.block,
            "timestamp": t.timestamp,
            "asset": t.asset,
            "amount_wei": str(t.amount_wei),
            "amount": t.amount_display,
        }
        self.emit("evidence", ev.model_dump(exclude_none=True))
        return ev, True

    def record_swap(
        self,
        swap: VerifiedSwap,
        sources: list[dict[str, str]],
        raw: dict[str, Any],
    ) -> tuple[Evidence, bool]:
        """Record an immutable verified ETH -> BTC THORChain swap."""
        existing_id = self._dedup_to_ev.get(swap.dedup_key)
        if existing_id is not None:
            return self.evidences[existing_id], False

        ev_id = self._next_ev_id()
        amount_display = f"{swap.inbound.amount_display} → {format_sat(swap.amount_sat)}"
        title = (
            f"THORChain Swap {amount_display} "
            f"{short_address(swap.inbound.sender)} → {short_address(swap.address)}"
        )
        summary: dict[str, str | int | float | bool | None] = {
            "tx_hash": swap.inbound.tx_hash,
            "btc_txid": swap.btc_txid,
            "btc_vout": swap.vout,
            "from": swap.inbound.sender,
            "to": swap.address,
            "inbound_amount": swap.inbound.amount_display,
            "inbound_amount_wei": str(swap.inbound.amount_wei),
            "outbound_amount_sat": str(swap.amount_sat),
            "outbound_amount": format_sat(swap.amount_sat),
            "eth_block": swap.inbound.block,
            "btc_block": swap.btc_block,
            "timestamp": swap.btc_timestamp or swap.inbound.timestamp,
        }
        ev = Evidence(
            ev_id=ev_id,
            kind="swap",
            chain=1,
            title=title,
            summary=summary,
            sources=[EvidenceSource(**s) for s in sources],
            raw=raw,
        )
        self.evidences[ev_id] = ev
        self._dedup_to_ev[swap.dedup_key] = ev_id
        self._transfer_meta[ev_id] = {
            "kind": "swap",
            "from_node": normalize_node_id(1, swap.inbound.sender),
            "to_node": normalize_node_id("btc", swap.address),
            "chain": 1,
            "target_chain": "btc",
            "tx_hash": swap.inbound.tx_hash,
            "target_tx_hash": swap.btc_txid,
            "block": swap.inbound.block,
            "timestamp": swap.btc_timestamp or swap.inbound.timestamp,
            "asset": "ETH -> BTC",
            "amount_wei": str(swap.amount_sat),
            "amount": amount_display,
        }
        self.emit("evidence", ev.model_dump(exclude_none=True))
        return ev, True

    def record_page(
        self,
        *,
        url: str,
        title: str,
        source_kind: str,
        snippet: str | None = None,
        raw: Any = None,
        fetched_at: str | None = None,
    ) -> tuple[Evidence, bool]:
        """Record an off-chain web / X search citation as immutable page evidence."""
        dedup_key = f"page:{url.strip()}"
        existing_id = self._dedup_to_ev.get(dedup_key)
        if existing_id is not None:
            return self.evidences[existing_id], False

        ev_id = self._next_ev_id()
        from datetime import datetime, timezone

        ts = fetched_at or datetime.now(timezone.utc).isoformat()
        ev = Evidence(
            ev_id=ev_id,
            kind="page",
            chain=self.chain,
            title=title[:140] if title else url[:140],
            summary={
                "source_type": source_kind,
                "url": url,
                "snippet": (snippet[:280] if snippet else None),
            },
            sources=[EvidenceSource(url=url, fetched_at=ts)],
            raw=raw if raw is not None else {"url": url, "source_type": source_kind},
        )
        self.evidences[ev_id] = ev
        self._dedup_to_ev[dedup_key] = ev_id
        self.emit("evidence", ev.model_dump(exclude_none=True))
        return ev, True

    def _ensure_node(
        self,
        node_id: str,
        *,
        role: str | None = None,
        status: str | None = None,
        note: str | None = None,
        pinned: bool | None = None,
    ) -> GraphNode:
        chain, address = parse_node_id(node_id)
        canonical_id = normalize_node_id(chain, address)
        attr = self.labels.lookup(chain, address)
        inferred_role = self.labels.infer_role(attr)

        existing = self.nodes.get(canonical_id)
        if existing is None:
            node = GraphNode(
                id=canonical_id,
                chain=chain,  # type: ignore[arg-type]
                address=address,
                label=attr.label if attr else None,
                label_source=attr.source if attr else None,
                label_tags=list(attr.tags) if attr and attr.tags else None,
                role=(role or inferred_role or "unknown"),  # type: ignore[arg-type]
                status=(status or "open"),  # type: ignore[arg-type]
                pinned=pinned,
                note=note,
            )
        else:
            updates: dict[str, Any] = {}
            if role is not None:
                updates["role"] = role
            if status is not None:
                updates["status"] = status
            if note is not None:
                updates["note"] = note
            if pinned is not None:
                updates["pinned"] = pinned
            # Always keep verified labels intact from AttributionStore
            if attr is not None:
                updates["label"] = attr.label
                updates["label_source"] = attr.source
                updates["label_tags"] = list(attr.tags) if attr.tags else None
            node = existing.model_copy(update=updates)

        self.nodes[canonical_id] = node
        return node

    def apply_agent_graph_ops(
        self, step: int, ops: list[dict[str, Any]]
    ) -> tuple[list[GraphOp], str]:
        """Validate & apply update_graph ops atomically. Emits upsert_node before upsert_edge."""
        # Validate all link ev_ids & node specs upfront so errors leave state untouched.
        for op in ops:
            op_type = op["op"]
            if op_type == "link":
                ev_id = op["ev_id"]
                if ev_id not in self._transfer_meta:
                    raise ValueError(
                        f"Unknown or non-transfer evidence ID '{ev_id}'. "
                        f"Available linkable IDs: {sorted(self._transfer_meta.keys())}"
                    )
            elif op_type == "draw":
                parse_node_id(op["from"])
                parse_node_id(op["to"])
            elif op_type == "node":
                if op.get("node_id"):
                    parse_node_id(op["node_id"])
                else:
                    normalize_node_id(op["chain"], op["address"])
            elif op_type == "remove":
                if not op.get("id"):
                    raise ValueError("remove op requires non-empty id")

        touched_nodes: dict[str, GraphNode] = {}
        touched_edges: dict[str, GraphEdge] = {}
        removed_nodes: list[str] = []
        removed_edges: list[str] = []

        for op in ops:
            op_type = op["op"]
            if op_type == "link":
                ev_id = op["ev_id"]
                meta = self._transfer_meta[ev_id]
                src_node = self._ensure_node(meta["from_node"])
                dst_node = self._ensure_node(meta["to_node"])
                touched_nodes[src_node.id] = src_node
                touched_nodes[dst_node.id] = dst_node

                edge = GraphEdge(
                    id=ev_id,
                    **{"from": meta["from_node"]},
                    to=meta["to_node"],
                    chain=meta["chain"],
                    target_chain=meta["target_chain"],
                    tx_hash=meta["tx_hash"],
                    target_tx_hash=meta["target_tx_hash"],
                    block=meta["block"],
                    timestamp=meta["timestamp"],
                    asset=meta["asset"],
                    amount_wei=meta["amount_wei"],
                    amount=meta["amount"],
                    kind=op["kind"],
                    reason=op.get("reason"),
                    ev_ids=[ev_id],
                    note=op.get("note"),
                )
                self.edges[edge.id] = edge
                touched_edges[edge.id] = edge

            elif op_type == "draw":
                from_id = normalize_node_id(*parse_node_id(op["from"]))
                to_id = normalize_node_id(*parse_node_id(op["to"]))
                src_node = self._ensure_node(from_id)
                dst_node = self._ensure_node(to_id)
                touched_nodes[src_node.id] = src_node
                touched_nodes[dst_node.id] = dst_node

                self._draw_counter += 1
                edge_id = f"DRAW-{self._draw_counter:02d}"
                edge = GraphEdge(
                    id=edge_id,
                    **{"from": from_id},
                    to=to_id,
                    chain=src_node.chain,
                    target_chain=(dst_node.chain if dst_node.chain != src_node.chain else None),
                    kind="hypothesis",
                    reason=op.get("reason") or "unverified_link",
                    ev_ids=[],
                    note=op["note"],
                )
                self.edges[edge.id] = edge
                touched_edges[edge.id] = edge

            elif op_type == "node":
                if op.get("node_id"):
                    c, a = parse_node_id(op["node_id"])
                    nid = normalize_node_id(c, a)
                else:
                    nid = normalize_node_id(op["chain"], op["address"])
                node = self._ensure_node(
                    nid,
                    role=op.get("role"),
                    status=op.get("status"),
                    note=op.get("note"),
                )
                touched_nodes[node.id] = node

            elif op_type == "remove":
                target_id = op["id"]
                if target_id in self.edges:
                    del self.edges[target_id]
                    touched_edges.pop(target_id, None)
                    removed_edges.append(target_id)
                elif target_id in self.nodes:
                    del self.nodes[target_id]
                    touched_nodes.pop(target_id, None)
                    removed_nodes.append(target_id)
                    # Cascade remove dangling edges
                    for eid, e in list(self.edges.items()):
                        if e.from_ == target_id or e.to == target_id:
                            del self.edges[eid]
                            touched_edges.pop(eid, None)
                            removed_edges.append(eid)

        # Always emit upsert_node before upsert_edge, then removals
        emitted_ops: list[GraphOp] = []
        for node in touched_nodes.values():
            emitted_ops.append(UpsertNodeOp(node=node))
        for edge in touched_edges.values():
            emitted_ops.append(UpsertEdgeOp(edge=edge))
        for eid in removed_edges:
            emitted_ops.append(RemoveEdgeOp(id=eid))
        for nid in removed_nodes:
            emitted_ops.append(RemoveNodeOp(id=nid))

        if emitted_ops:
            self.emit(
                "graph_patch",
                {
                    "step": step,
                    "actor": "agent",
                    "ops": [o.model_dump(by_alias=True, exclude_none=True) for o in emitted_ops],
                },
            )

        summary_parts = []
        if touched_nodes:
            summary_parts.append(f"{len(touched_nodes)} node{'s' if len(touched_nodes) != 1 else ''}")
        if touched_edges:
            summary_parts.append(f"{len(touched_edges)} edge{'s' if len(touched_edges) != 1 else ''}")
        if removed_nodes or removed_edges:
            summary_parts.append(f"{len(removed_nodes) + len(removed_edges)} removed")
        summary = ", ".join(summary_parts) if summary_parts else "no changes"
        return emitted_ops, summary

    def submit_steer(self, steer: SteerRequest) -> None:
        """Record investigator steer, apply instant prune/pin patch, and wake agent loop."""
        self.emit("steer", steer.model_dump(exclude_none=True))

        if steer.action == "stop":
            self._stop_requested = True

        if steer.action == "prune" and steer.node_id and steer.node_id in self.nodes:
            updated = self._ensure_node(steer.node_id, status="pruned")
            self.emit(
                "graph_patch",
                {
                    "step": 0,
                    "actor": "investigator",
                    "ops": [UpsertNodeOp(node=updated).model_dump(by_alias=True, exclude_none=True)],
                },
            )
        elif steer.action == "pin" and steer.node_id and steer.node_id in self.nodes:
            updated = self._ensure_node(steer.node_id, pinned=True)
            self.emit(
                "graph_patch",
                {
                    "step": 0,
                    "actor": "investigator",
                    "ops": [UpsertNodeOp(node=updated).model_dump(by_alias=True, exclude_none=True)],
                },
            )

        if self.pending_question is not None and (
            steer.action in ("answer", "stop", "deep_dive", "message")
        ):
            self.pending_question = None

        self._steer_queue.put_nowait(steer)

    def drain_steers(self) -> list[SteerRequest]:
        steers: list[SteerRequest] = []
        while not self._steer_queue.empty():
            steers.append(self._steer_queue.get_nowait())
        return steers

    async def wait_for_steer(self, timeout: float = 300.0) -> SteerRequest | None:
        try:
            return await asyncio.wait_for(self._steer_queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    def snapshot(self) -> CaseSnapshot:
        return CaseSnapshot(
            case_id=self.case_id,
            chain=self.chain,
            seed_tx=self.seed_tx,
            seed_address=self.seed_address,
            goal=self.goal,
            model=self.model,
            mode=self.mode,  # type: ignore[arg-type]
            status=self.status,
            nodes=list(self.nodes.values()),
            edges=list(self.edges.values()),
            evidence=[
                EvidenceRef(ev_id=e.ev_id, kind=e.kind, chain=e.chain, title=e.title)
                for e in self.evidences.values()
            ],
            events=list(self.events),
            report=self.report,
            pending_question=self.pending_question,
        )

    def summary(self) -> CaseSummary:
        return CaseSummary(
            case_id=self.case_id,
            chain=self.chain,
            seed_tx=self.seed_tx,
            seed_address=self.seed_address,
            goal=self.goal,
            status=self.status,
            nodes_count=len(self.nodes),
            edges_count=len(self.edges),
            evidence_count=len(self.evidences),
        )

    @classmethod
    def rebuild_from_jsonl(cls, path: Path, labels: AttributionStore) -> CaseStore:
        """Rebuild full CaseSnapshot state from an append-only JSONL case log."""
        raw_lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not raw_lines:
            raise ValueError(f"Empty case log: {path}")
        parsed = [CaseEvent.model_validate_json(line) for line in raw_lines]
        first = parsed[0]
        if first.type != "case_started":
            raise ValueError(f"Case log {path} does not start with case_started")
        d = first.data
        seed = d.get("seed") or {}
        store = cls(
            case_id=first.case_id,
            chain=d["chain"],
            seed_tx=seed.get("tx_hash"),
            seed_address=seed.get("address"),
            goal=d["goal"],
            model=d["model"],
            mode=d.get("mode", "live"),
            labels=labels,
            jsonl_path=None,  # read-only rebuild; caller can reattach if resuming
        )
        store.events = parsed
        store._seq = parsed[-1].seq
        for ev in parsed:
            if ev.type == "evidence":
                evidence = Evidence.model_validate(ev.data)
                store.evidences[evidence.ev_id] = evidence
            elif ev.type == "graph_patch":
                for op in ev.data.get("ops", []):
                    kind = op.get("op")
                    if kind == "upsert_node":
                        n = GraphNode.model_validate(op["node"])
                        store.nodes[n.id] = n
                    elif kind == "upsert_edge":
                        e = GraphEdge.model_validate(op["edge"])
                        store.edges[e.id] = e
                    elif kind == "remove_node":
                        nid = op["id"]
                        store.nodes.pop(nid, None)
                    elif kind == "remove_edge":
                        store.edges.pop(op["id"], None)
            elif ev.type == "question":
                store.pending_question = QuestionData.model_validate(ev.data)
                store.status = "waiting"
            elif ev.type == "steer":
                store.pending_question = None
                if store.status == "waiting":
                    store.status = "running"
            elif ev.type == "report":
                store.report = ReportData.model_validate(ev.data)
            elif ev.type == "case_finished":
                store.pending_question = None
                store.status = ev.data["status"]
        return store
