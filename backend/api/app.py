"""FastAPI application serving ChainSnitch cases, SSE streams, evidence, dossiers and replays."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from backend.config import Settings, get_settings
from backend.forensics.cache import CachedHttpClient
from backend.forensics.evidence import evm_address, evm_tx_hash
from backend.forensics.labels import AttributionStore
from backend.forensics.osint import OsintClient
from backend.forensics.routescan import RoutescanClient
from backend.forensics.swaps import ThorchainClient
from backend.harness.agent import run_case_loop
from backend.harness.grok_client import ModelSession
from backend.harness.store import CaseStore
from backend.harness.verifier import build_dossier
from backend.models import (
    CaseCreated,
    CaseEvent,
    CaseSnapshot,
    CaseSummary,
    CreateCase,
    DossierExport,
    Evidence,
    HealthResponse,
    PresetCase,
    ReplayInfo,
    SteerRequest,
)

_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

REFERENCE_CASES: list[PresetCase] = [
    PresetCase(
        id="ronin-eth",
        title="Ronin Bridge Exploit",
        subtitle="Ethereum · 500 ETH clean hop → 5 ETH hop → 750 ETH mixed-funds deposit",
        chain=1,
        tx_hash="0x47798dbe0585d1c5635ecbd7b16d18ad5d81577f523e2ea42d87190bcbda0715",
        default_goal=(
            "Follow the 500 ETH sent by the Ronin Bridge Exploiter, check outbound and inbound "
            "transfers on the recipient in blocks 14472042-14474042, classify facts vs mixed_funds "
            "hypotheses, and enrich with X/web OSINT context."
        ),
        tags=["ethereum", "ofac-sanctioned", "mixed_funds"],
    ),
    PresetCase(
        id="stars-arena-avax",
        title="Stars Arena Exploit",
        subtitle="Avalanche C-Chain · 11 internal transfers draining 266,103.97 AVAX",
        chain=43114,
        tx_hash="0x4f37ffecdad598f53b8d5a2d9df98e3c00fbda4328585eb9947a412b5fe17ac5",
        default_goal=(
            "Inspect the Stars Arena exploit transaction on Avalanche C-Chain, map the internal "
            "AVAX movements including the 266,103.97 AVAX drain to the exploiter, check subsequent "
            "outflows, and enrich with public postmortem context."
        ),
        tags=["avalanche", "internal-transfers", "exploit"],
    ),
    PresetCase(
        id="thorchain-eth-btc",
        title="THORChain Cross-Chain Swap",
        subtitle="Trace 0.069 ETH from Ethereum to Bitcoin",
        chain=1,
        tx_hash="0xd6c5fee6eb90e6485cf672db6e11eccaa52bad70f2c3ce11dbe7fed1b9862e3f",
        default_goal=(
            "Inspect this Ethereum transfer and verify via THORChain Midgard and Bitcoin "
            "Mempool.space whether it completed a cross-chain ETH -> BTC swap. Draw the verified "
            "cross-chain link only if memo, exact amounts, and confirmed BTC output all match."
        ),
        tags=["cross-chain", "ethereum", "bitcoin", "thorchain"],
    ),
]


class CaseManager:
    """Owns active in-memory CaseStores, background tasks, and JSONL disk lookup."""

    def __init__(
        self,
        settings: Settings,
        *,
        http: CachedHttpClient | None = None,
        routescan: RoutescanClient | None = None,
        thorchain: ThorchainClient | None = None,
        labels: AttributionStore | None = None,
        session_factory: Callable[[Settings, str], ModelSession] | None = None,
    ):
        self.settings = settings
        self.settings.cache_dir.mkdir(parents=True, exist_ok=True)
        self.settings.cases_dir.mkdir(parents=True, exist_ok=True)
        self.http = http or CachedHttpClient(
            settings.cache_dir,
            timeout=settings.http_timeout_seconds,
            max_concurrency=settings.http_max_concurrency,
        )
        self._owns_http = http is None
        self.routescan = routescan or RoutescanClient(self.http, settings.routescan_base_url)
        self.thorchain = thorchain or ThorchainClient(
            self.http,
            self.routescan,
            settings.midgard_base_url,
            settings.mempool_base_url,
        )
        self.labels = labels if labels is not None else AttributionStore.from_file(settings.labels_path)
        self.osint = OsintClient(settings)
        self.session_factory = session_factory

        self.cases: dict[str, CaseStore] = {}
        self.tasks: dict[str, asyncio.Task[None]] = {}

    async def aclose(self) -> None:
        for task in list(self.tasks.values()):
            if not task.done():
                task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        if self._owns_http:
            await self.http.aclose()

    def create_case(self, req: CreateCase, api_key: str = "") -> CaseStore:
        tx_hash_norm = evm_tx_hash(req.tx_hash) if req.tx_hash else None
        addr_norm = evm_address(req.address) if req.address else None
        if not tx_hash_norm and not addr_norm:
            raise ValueError("Provide either tx_hash or address")
        case_id = f"case-{uuid.uuid4().hex[:10]}"
        seed_label = f"transaction {tx_hash_norm}" if tx_hash_norm else f"address {addr_norm}"
        goal = (req.goal or "").strip() or (
            f"Follow the funds from {seed_label} on chain {req.chain} "
            "and report observed facts, hypotheses and open questions."
        )
        jsonl_path = self.settings.cases_dir / f"{case_id}.jsonl"
        store = CaseStore(
            case_id=case_id,
            chain=req.chain,
            seed_tx=tx_hash_norm,
            seed_address=addr_norm,
            goal=goal,
            model=self.settings.grok_model,
            mode="live",
            labels=self.labels,
            jsonl_path=jsonl_path,
        )
        self.cases[case_id] = store
        task = asyncio.create_task(
            run_case_loop(
                store,
                self.settings.model_copy(update={"xai_api_key": api_key}) if api_key else self.settings,
                self.routescan,
                self.thorchain,
                self.labels,
                osint=self.osint,
                session_factory=self.session_factory,
            ),
            name=f"case-{case_id}",
        )
        self.tasks[case_id] = task
        return store

    def get_case(self, case_id: str) -> CaseStore | None:
        if not _SAFE_NAME_RE.fullmatch(case_id):
            return None
        if case_id in self.cases:
            return self.cases[case_id]
        jsonl_path = self.settings.cases_dir / f"{case_id}.jsonl"
        if jsonl_path.exists():
            rebuilt = CaseStore.rebuild_from_jsonl(jsonl_path, self.labels)
            self.cases[case_id] = rebuilt
            return rebuilt
        return None

    def list_cases(self) -> list[CaseSummary]:
        seen: set[str] = set()
        summaries: list[CaseSummary] = []
        for cid, store in self.cases.items():
            seen.add(cid)
            summaries.append(store.summary())
        if self.settings.cases_dir.exists():
            for path in sorted(self.settings.cases_dir.glob("*.jsonl"), reverse=True):
                cid = path.stem
                if cid in seen or not _SAFE_NAME_RE.fullmatch(cid):
                    continue
                try:
                    rebuilt = CaseStore.rebuild_from_jsonl(path, self.labels)
                    summaries.append(rebuilt.summary())
                except Exception:
                    continue
        return summaries

    def list_replays(self) -> list[ReplayInfo]:
        rec_dir = self.settings.recordings_dir
        if not rec_dir.exists():
            return []
        infos: list[ReplayInfo] = []
        for path in sorted(rec_dir.glob("*.json")):
            if not _SAFE_NAME_RE.fullmatch(path.stem):
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                info = ReplayInfo.model_validate(payload["info"])
                infos.append(info)
            except Exception:
                continue
        return infos

    def load_replay(self, name: str) -> list[CaseEvent] | None:
        if not _SAFE_NAME_RE.fullmatch(name):
            return None
        path = self.settings.recordings_dir / f"{name}.json"
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw_events = payload.get("events") if isinstance(payload, dict) else None
        if not isinstance(raw_events, list):
            return None
        return [CaseEvent.model_validate(ev) for ev in raw_events]


def _format_sse(event: CaseEvent) -> str:
    payload = event.model_dump_json(by_alias=True, exclude_none=True)
    return f"id: {event.seq}\nevent: {event.type}\ndata: {payload}\n\n"


def create_app(
    settings: Settings | None = None,
    *,
    manager: CaseManager | None = None,
    session_factory: Callable[[Settings, str], ModelSession] | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    case_manager = manager or CaseManager(cfg, session_factory=session_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await case_manager.aclose()

    app = FastAPI(
        title="ChainSnitch API",
        version="1.0.0",
        description="Hybrid Grok crypto-forensics investigator with evidence-linked live graph SSE.",
        lifespan=lifespan,
    )
    app.state.manager = case_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            grok_configured=cfg.grok_configured,
            model=cfg.grok_model,
            native_tools=cfg.native_tools,
            labels_count=len(case_manager.labels),
        )

    @app.get("/api/presets", response_model=list[PresetCase])
    async def presets() -> list[PresetCase]:
        return [case for case in REFERENCE_CASES if case.id == "thorchain-eth-btc"]

    @app.post("/api/cases", response_model=CaseCreated, status_code=201)
    async def create_case(body: CreateCase, x_xai_key: str = Header(default="")) -> CaseCreated:
        try:
            if not body.tx_hash and not body.address:
                raise ValueError("Provide either tx_hash or address")
            if body.tx_hash:
                evm_tx_hash(body.tx_hash)
            if body.address:
                evm_address(body.address)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store = case_manager.create_case(body, x_xai_key.strip())
        return CaseCreated(case_id=store.case_id)

    @app.get("/api/cases", response_model=list[CaseSummary])
    async def list_cases() -> list[CaseSummary]:
        return case_manager.list_cases()

    @app.get("/api/cases/{case_id}", response_model=CaseSnapshot, response_model_exclude_none=True)
    async def get_case(case_id: str) -> CaseSnapshot:
        store = case_manager.get_case(case_id)
        if store is None:
            raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")
        return store.snapshot()

    @app.get("/api/cases/{case_id}/stream")
    async def stream_case(
        case_id: str,
        request: Request,
        after_seq: int = Query(default=0, ge=0),
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ) -> StreamingResponse:
        store = case_manager.get_case(case_id)
        if store is None:
            raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")

        cursor_seq = after_seq
        if last_event_id and last_event_id.strip().isdigit():
            cursor_seq = max(cursor_seq, int(last_event_id.strip()))

        async def event_generator() -> AsyncIterator[str]:
            queue = store.subscribe()
            last_sent = cursor_seq
            try:
                # 1. Flush historical events past cursor_seq
                for past in list(store.events):
                    if past.seq > last_sent:
                        last_sent = past.seq
                        yield _format_sse(past)

                if store.status in ("done", "stopped", "error"):
                    return

                # 2. Tail live events with periodic keepalive pings
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        if store.status in ("done", "stopped", "error"):
                            break
                        yield ": ping\n\n"
                        continue
                    if item is None:
                        break
                    if item.seq > last_sent:
                        last_sent = item.seq
                        yield _format_sse(item)
                    if item.type == "case_finished":
                        break
            finally:
                store.unsubscribe(queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get(
        "/api/cases/{case_id}/evidence/{ev_id}",
        response_model=Evidence,
        response_model_exclude_none=True,
    )
    async def get_evidence(case_id: str, ev_id: str) -> Evidence:
        store = case_manager.get_case(case_id)
        if store is None:
            raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")
        ev = store.evidences.get(ev_id)
        if ev is None:
            raise HTTPException(status_code=404, detail=f"Evidence '{ev_id}' not found in case '{case_id}'")
        return ev

    @app.post("/api/cases/{case_id}/steer", status_code=202)
    async def steer_case(case_id: str, body: SteerRequest) -> dict[str, bool]:
        store = case_manager.get_case(case_id)
        if store is None:
            raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")
        if store.status in ("done", "stopped", "error"):
            raise HTTPException(
                status_code=409,
                detail=f"Case '{case_id}' is already finished ({store.status})",
            )
        store.submit_steer(body)
        return {"ok": True}

    @app.get("/api/cases/{case_id}/dossier", response_model=DossierExport)
    async def get_dossier(case_id: str) -> DossierExport:
        store = case_manager.get_case(case_id)
        if store is None:
            raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")
        return build_dossier(store.snapshot(), store.evidences)

    @app.get("/api/replays", response_model=list[ReplayInfo])
    async def list_replays() -> list[ReplayInfo]:
        return case_manager.list_replays()

    @app.get("/api/replays/{name}", response_model=list[CaseEvent], response_model_exclude_none=True)
    async def get_replay(name: str) -> list[CaseEvent]:
        events = case_manager.load_replay(name)
        if events is None:
            raise HTTPException(status_code=404, detail=f"Replay '{name}' not found")
        return events

    return app


app = create_app()
