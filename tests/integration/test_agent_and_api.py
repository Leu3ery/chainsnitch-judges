"""End-to-end integration tests for hybrid Grok loop, FastAPI endpoints, SSE, steering & replays."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.api.app import CaseManager, create_app
from backend.config import Settings
from backend.forensics.cache import CachedHttpClient
from backend.forensics.labels import AttributionStore
from backend.harness.grok_client import ModelTurn, PageCitation, ToolInvocation
from backend.harness.store import CaseStore
from evals.replay import MANIFEST, capture, cases


def _fixture_transport() -> httpx.MockTransport:
    """Offline HTTP transport serving the 37 SHA-256 pinned real blockchain captures."""
    url_to_data: dict[str, Any] = {
        entry["source"]: capture(name) for name, entry in MANIFEST.items()
    }
    empty_list = {"status": "0", "message": "No transactions found", "result": []}

    # Synthetic ascending txlist for Ronin recipient 0x9fae..533f in blocks 14472042..14474042
    # built strictly from pinned hero/outgoing/mixed captures.
    hero_tx = capture("hero_tx")["result"]
    out_tx = capture("outgoing_tx")["result"]
    mixed_tx = capture("mixed_tx")["result"]

    def _row(tx: dict[str, Any]) -> dict[str, str]:
        return {
            "blockNumber": str(int(tx["blockNumber"], 16)),
            "timeStamp": str(int(tx["blockTimestamp"], 16)),
            "hash": tx["hash"],
            "transactionIndex": str(int(tx["transactionIndex"], 16)),
            "from": tx["from"],
            "to": tx["to"],
            "value": str(int(tx["value"], 16)),
            "gasUsed": "21000",
            "isError": "0",
            "input": "0x",
        }

    ronin_explore_url = (
        "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"
        "?module=account&action=txlist"
        "&address=0x9fae13de16d34873246e48b514fc88581751533f"
        "&startblock=14472042&endblock=14474042&page=1&offset=100&sort=asc"
    )
    url_to_data[ronin_explore_url] = {
        "status": "1",
        "message": "OK",
        "result": [_row(hero_tx), _row(out_tx), _row(mixed_tx)],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in url_to_data:
            return httpx.Response(200, json=url_to_data[url])
        if "action=txlistinternal" in url:
            return httpx.Response(200, json=empty_list)
        return httpx.Response(404, json={"error": f"No offline fixture for {url}"})

    return httpx.MockTransport(handler)


class ScriptedSession:
    """Deterministic fake Grok session implementing ModelSession for offline E2E runs."""

    def __init__(self, turns: list[ModelTurn]):
        self.model = "grok-4.20-scripted"
        self._turns = list(turns)
        self.user_messages: list[str] = []
        self.tool_results: list[tuple[str, str]] = []

    def add_user(self, content: str) -> None:
        self.user_messages.append(content)

    def add_tool_result(self, call_id: str, content: str) -> None:
        self.tool_results.append((call_id, content))

    async def next_turn(self, *, allow_tools: bool = True) -> ModelTurn:
        if not self._turns:
            return ModelTurn(text="## Facts\n- Done.\n\n## Hypotheses\n- None.\n\n## Open questions\n- None.")
        return self._turns.pop(0)

    async def aclose(self) -> None:
        return None


def _build_test_settings(tmp_path: Path) -> Settings:
    return Settings(
        xai_api_key="test-key",
        grok_model="grok-4.20-scripted",
        grok_use_native_tools=True,
        data_dir=tmp_path / "data",
        recordings_dir=tmp_path / "recordings",
        max_steps=15,
    )


async def test_ronin_e2e_api_sse_steering_osint_citations_dossier_and_reload(tmp_path: Path):
    settings = _build_test_settings(tmp_path)
    ronin_tx = cases("native")["hero"]["tx_hash"]

    scripted = ScriptedSession(
        [
            # Turn 1: server-side X search + draw EV-01 fact + test unknown EV-99 & malformed hash
            ModelTurn(
                text="Drawing the 500 ETH seed transfer as a fact and verifying public X context.",
                server_tool_calls=[
                    ToolInvocation(
                        call_id="srv_x1",
                        name="x_search",
                        args={"query": "0x098b716b8aaf21512996dc57eb0615e2383e2f96 Ronin"},
                        origin="server",
                        raw_type="x_search_tool",
                    )
                ],
                citations=[
                    PageCitation(
                        url="https://x.com/zachxbt/status/1508500000000000000",
                        source_kind="x_search",
                        title="X post on Ronin Bridge exploit",
                    )
                ],
                client_tool_calls=[
                    ToolInvocation(
                        call_id="c1",
                        name="update_graph",
                        args={
                            "ops": [
                                {"op": "link", "ev_id": "EV-01", "kind": "fact"},
                                {
                                    "op": "node",
                                    "node_id": "1:0x098b716b8aaf21512996dc57eb0615e2383e2f96",
                                    "role": "seed",
                                    "status": "done",
                                },
                                {
                                    "op": "node",
                                    "node_id": "1:0x9fae13de16d34873246e48b514fc88581751533f",
                                    "role": "suspect",
                                    "note": "Empty before EV-01.",
                                },
                            ]
                        },
                    ),
                    # Error handling checks: invalid ev_id and malformed 42-hex hash
                    ToolInvocation(
                        call_id="c_bad_ev",
                        name="update_graph",
                        args={"ops": [{"op": "link", "ev_id": "EV-99", "kind": "fact"}]},
                    ),
                    ToolInvocation(
                        call_id="c_bad_hash",
                        name="inspect_tx",
                        args={"chain": 1, "tx_hash": "0x" + "a" * 42},
                    ),
                ],
                tokens=420,
                cost_usd=0.0021,
            ),
            # Turn 2: pause and ask investigator
            ModelTurn(
                text="0x9fae…533f is the only open lead; asking whether to follow it.",
                client_tool_calls=[
                    ToolInvocation(
                        call_id="c2",
                        name="ask_investigator",
                        args={
                            "question": "Follow 0x9fae…533f outflows or stop?",
                            "options": ["Deep Dive 0x9fae…533f", "Stop"],
                        },
                    )
                ],
                tokens=180,
                cost_usd=0.0009,
            ),
            # Turn 3: explore address after investigator answer
            ModelTurn(
                text="Exploring 0x9fae…533f transfers in blocks 14472042-14474042.",
                client_tool_calls=[
                    ToolInvocation(
                        call_id="c3",
                        name="explore_address",
                        args={
                            "chain": 1,
                            "address": "0x9fae13de16d34873246e48b514fc88581751533f",
                            "direction": "both",
                            "from_block": 14472042,
                            "to_block": 14474042,
                            "limit": 10,
                        },
                    )
                ],
                tokens=250,
                cost_usd=0.0012,
            ),
            # Turn 4: draw 5 ETH fact (EV-03) and 750 ETH mixed_funds hypothesis (EV-04) + grey draw
            ModelTurn(
                text="Drawing 5 ETH as fact and 750 ETH as mixed_funds hypothesis.",
                client_tool_calls=[
                    ToolInvocation(
                        call_id="c4",
                        name="update_graph",
                        args={
                            "ops": [
                                {
                                    "op": "node",
                                    "node_id": "1:0xbc771fb7b6a8876d09fd2e3e2f17fbc91896d8c8",
                                    "role": "hop",
                                },
                                {"op": "link", "ev_id": "EV-03", "kind": "fact"},
                                {
                                    "op": "link",
                                    "ev_id": "EV-04",
                                    "kind": "hypothesis",
                                    "reason": "mixed_funds",
                                    "note": "Opening balance was 32,103,411,039,000 wei.",
                                },
                                {
                                    "op": "draw",
                                    "from": "1:0xbc771fb7b6a8876d09fd2e3e2f17fbc91896d8c8",
                                    "to": "1:0x28c6c06298d514db089934071355e5743bf21d60",
                                    "note": "Unverified lead to check next",
                                },
                            ]
                        },
                    )
                ],
                tokens=310,
                cost_usd=0.0015,
            ),
            # Turn 5: final Markdown report with valid refs + intentional bad ref [EV-3]
            ModelTurn(
                text=(
                    "## Facts\n"
                    "- Ronin Bridge Exploiter sent 500 ETH to `0x9fae…533f` (opening 0 wei) [EV-01].\n"
                    "- `0x9fae…533f` sent 5 ETH to `0xbc77…d8c8` (opening 0 wei) [EV-03].\n"
                    "- Public X context noted [EV-02].\n\n"
                    "## Hypotheses\n"
                    "- 750 ETH arrived on a 32,103,411,039,000 wei balance (`mixed_funds`) [EV-04] (bad ref [EV-3]).\n\n"
                    "## Open questions\n"
                    "- Where did post-mixing outflows go?\n"
                ),
                tokens=200,
                cost_usd=0.001,
            ),
        ]
    )

    async with httpx.AsyncClient(transport=_fixture_transport()) as raw_http:
        cached_http = CachedHttpClient(settings.cache_dir, client=raw_http)
        manager = CaseManager(
            settings,
            http=cached_http,
            session_factory=lambda _s, _p: scripted,
        )
        app = create_app(settings, manager=manager)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Health & Presets
            h = (await client.get("/api/health")).json()
            assert h["status"] == "ok"
            assert h["grok_configured"] is True
            assert "x_search" in h["native_tools"]
            assert h["labels_count"] > 500

            presets = (await client.get("/api/presets")).json()
            assert [p["id"] for p in presets] == ["thorchain-eth-btc"]
            assert presets[0]["chain"] == 1

            # 2. Reject malformed seed hash before creating a case
            bad = await client.post("/api/cases", json={"chain": 1, "tx_hash": "0x" + "1" * 42})
            assert bad.status_code == 422

            # 3. Create Ronin case
            created = await client.post("/api/cases", json={"chain": 1, "tx_hash": ronin_tx})
            assert created.status_code == 201
            case_id = created.json()["case_id"]

            # 4. Wait until Grok pauses on ask_investigator
            for _ in range(50):
                snap = (await client.get(f"/api/cases/{case_id}")).json()
                if snap["status"] == "waiting":
                    break
                await asyncio.sleep(0.02)
            assert snap["status"] == "waiting"
            assert snap["pending_question"]["question_id"] == "q1"

            # Verify error tool results were returned to Grok cleanly
            bad_ev_res = dict(scripted.tool_results)["c_bad_ev"]
            assert json.loads(bad_ev_res)["ok"] is False
            bad_hash_res = dict(scripted.tool_results)["c_bad_hash"]
            assert json.loads(bad_hash_res)["ok"] is False

            # 5. Send pin + answer via POST /steer
            pin_resp = await client.post(
                f"/api/cases/{case_id}/steer",
                json={"action": "pin", "node_id": "1:0x098b716b8aaf21512996dc57eb0615e2383e2f96"},
            )
            assert pin_resp.status_code == 202

            ans_resp = await client.post(
                f"/api/cases/{case_id}/steer",
                json={"action": "answer", "question_id": "q1", "text": "Deep Dive 0x9fae…533f"},
            )
            assert ans_resp.status_code == 202

            # Wait for completion
            await manager.tasks[case_id]

            # 6. Verify final snapshot
            final_snap = (await client.get(f"/api/cases/{case_id}")).json()
            assert final_snap["status"] == "done"
            edges_by_id = {e["id"]: e for e in final_snap["edges"]}
            assert edges_by_id["EV-01"]["kind"] == "fact"
            assert edges_by_id["EV-01"]["amount"] == "500 ETH"
            assert edges_by_id["EV-03"]["kind"] == "fact"
            assert edges_by_id["EV-03"]["amount"] == "5 ETH"
            assert edges_by_id["EV-04"]["kind"] == "hypothesis"
            assert edges_by_id["EV-04"]["reason"] == "mixed_funds"
            assert edges_by_id["EV-04"]["amount"] == "750 ETH"
            assert edges_by_id["DRAW-01"]["ev_ids"] == []
            assert "amount" not in edges_by_id["DRAW-01"]

            # Citations: EV-01..04 ok=True, EV-3 ok=False
            cites = {c["ev_id"]: c["ok"] for c in final_snap["report"]["citations"]}
            assert cites["EV-01"] is True
            assert cites["EV-02"] is True
            assert cites["EV-03"] is True
            assert cites["EV-04"] is True
            assert cites["EV-3"] is False

            # 7. Verify SSE stream + Last-Event-ID resumption (zero duplicates!)
            sse_full = await client.get(f"/api/cases/{case_id}/stream")
            assert sse_full.status_code == 200
            full_frames = [
                json.loads(line.removeprefix("data: "))
                for line in sse_full.text.splitlines()
                if line.startswith("data: ")
            ]
            assert len(full_frames) == len(final_snap["events"])
            assert [f["seq"] for f in full_frames] == list(range(1, len(full_frames) + 1))

            mid_seq = len(full_frames) // 2
            sse_resume = await client.get(
                f"/api/cases/{case_id}/stream", headers={"Last-Event-ID": str(mid_seq)}
            )
            resumed_frames = [
                json.loads(line.removeprefix("data: "))
                for line in sse_resume.text.splitlines()
                if line.startswith("data: ")
            ]
            assert [f["seq"] for f in resumed_frames] == list(range(mid_seq + 1, len(full_frames) + 1))

            # 8. Evidence endpoint returns raw untouched response
            ev1 = (await client.get(f"/api/cases/{case_id}/evidence/EV-01")).json()
            assert ev1["raw"]["transaction"]["result"]["hash"] == ronin_tx

            # 9. Dossier export
            dossier = (await client.get(f"/api/cases/{case_id}/dossier")).json()
            assert "Ronin Bridge Exploiter" in dossier["markdown"]
            assert "Asset Preservation" in dossier["freeze_request"]
            assert dossier["evidence_count"] == 4

            # 10. Cold-restart JSONL rebuild preserves graph + report citations
            rebuilt = CaseStore.rebuild_from_jsonl(
                settings.cases_dir / f"{case_id}.jsonl", manager.labels
            ).snapshot()
            assert rebuilt.status == "done"
            assert len(rebuilt.nodes) == len(final_snap["nodes"])
            assert len(rebuilt.edges) == len(final_snap["edges"])
            assert rebuilt.report is not None
            assert {c.ev_id: c.ok for c in rebuilt.report.citations} == cites

            # 11. Replays endpoint & path traversal protection
            assert (await client.get("/api/replays")).json() == []
            assert (await client.get("/api/replays/..%2Fetc%2Fpasswd")).status_code == 404

        await manager.aclose()


async def test_thorchain_crosschain_swap_and_stars_arena_e2e(tmp_path: Path):
    settings = _build_test_settings(tmp_path)
    swap_tx = cases("crosschain")["swap"]["tx_hash"]
    stars_tx = cases("native")["stars"]["tx_hash"]

    async with httpx.AsyncClient(transport=_fixture_transport()) as raw_http:
        cached_http = CachedHttpClient(settings.cache_dir, client=raw_http)

        # --- Case A: THORChain ETH -> BTC verified cross-chain swap ---
        swap_session = ScriptedSession(
            [
                ModelTurn(
                    text="Checking THORChain Midgard and Mempool.space for ETH -> BTC swap.",
                    client_tool_calls=[
                        ToolInvocation(call_id="s1", name="check_thorchain_swap", args={"tx_hash": swap_tx})
                    ],
                ),
                ModelTurn(
                    text="Swap verified on Bitcoin mainnet; linking EV-02 on the graph.",
                    client_tool_calls=[
                        ToolInvocation(
                            call_id="s2",
                            name="update_graph",
                            args={"ops": [{"op": "link", "ev_id": "EV-02", "kind": "fact"}]},
                        )
                    ],
                ),
                ModelTurn(
                    text="## Facts\n- Verified ETH -> BTC THORChain swap [EV-02].\n\n## Hypotheses\n- None.\n\n## Open questions\n- None."
                ),
            ]
        )
        manager_swap = CaseManager(settings, http=cached_http, session_factory=lambda _s, _p: swap_session)
        app_swap = create_app(settings, manager=manager_swap)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_swap), base_url="http://test") as client:
            cid = (await client.post("/api/cases", json={"chain": 1, "tx_hash": swap_tx})).json()["case_id"]
            await manager_swap.tasks[cid]
            snap = (await client.get(f"/api/cases/{cid}")).json()
            assert snap["status"] == "done"
            edge = next(e for e in snap["edges"] if e["id"] == "EV-02")
            assert edge["kind"] == "fact"
            assert edge["chain"] == 1
            assert edge["target_chain"] == "btc"
            assert edge["target_tx_hash"] == "1975ef8a785cc162f451a638f834db43f5f0c67aaa5b3b1b728bdfc9fd5c26c6"
            assert edge["to"].startswith("btc:bc1q")
            assert edge["amount_wei"] == "221535"
        await manager_swap.aclose()

        # --- Case B: Stars Arena (Avalanche C-Chain) 1 outer + 11 internal rows = 12 ---
        stars_session = ScriptedSession(
            [
                ModelTurn(
                    text="Linking final 266,103.97278 AVAX internal transfer (EV-12) as unknown_balance hypothesis.",
                    client_tool_calls=[
                        ToolInvocation(
                            call_id="a1",
                            name="update_graph",
                            args={
                                "ops": [
                                    {
                                        "op": "link",
                                        "ev_id": "EV-12",
                                        "kind": "hypothesis",
                                        "reason": "unknown_balance",
                                    }
                                ]
                            },
                        )
                    ],
                ),
                ModelTurn(
                    text="## Facts\n- 1 outer + 11 internal transfers observed.\n\n## Hypotheses\n- Final drain 266,103.97278 AVAX [EV-12].\n\n## Open questions\n- Follow AVAX outflows."
                ),
            ]
        )
        manager_stars = CaseManager(settings, http=cached_http, session_factory=lambda _s, _p: stars_session)
        app_stars = create_app(settings, manager=manager_stars)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_stars), base_url="http://test") as client:
            cid = (await client.post("/api/cases", json={"chain": 43114, "tx_hash": stars_tx})).json()["case_id"]
            await manager_stars.tasks[cid]
            snap = (await client.get(f"/api/cases/{cid}")).json()
            assert snap["status"] == "done"
            assert len(snap["evidence"]) == 12
            edge = next(e for e in snap["edges"] if e["id"] == "EV-12")
            assert edge["chain"] == 43114
            assert edge["asset"] == "AVAX"
            assert edge["amount_wei"] == "266103972780000000000000"
            assert edge["kind"] == "hypothesis"
            assert edge["reason"] == "unknown_balance"
        await manager_stars.aclose()


async def test_loop_detection_guards_repeated_identical_tool_calls(tmp_path: Path):
    settings = _build_test_settings(tmp_path)
    ronin_tx = cases("native")["hero"]["tx_hash"]

    repeated_call = ToolInvocation(call_id="r", name="inspect_tx", args={"chain": 1, "tx_hash": ronin_tx})
    looping = ScriptedSession(
        [
            ModelTurn(text="Try 1", client_tool_calls=[ToolInvocation("r1", "inspect_tx", {"chain": 1, "tx_hash": ronin_tx})]),
            ModelTurn(text="Try 2", client_tool_calls=[ToolInvocation("r2", "inspect_tx", {"chain": 1, "tx_hash": ronin_tx})]),
            ModelTurn(text="Try 3", client_tool_calls=[ToolInvocation("r3", "inspect_tx", {"chain": 1, "tx_hash": ronin_tx})]),
            ModelTurn(text="## Facts\n- Stopped looping [EV-01].\n\n## Hypotheses\n- None.\n\n## Open questions\n- None."),
        ]
    )
    del repeated_call

    async with httpx.AsyncClient(transport=_fixture_transport()) as raw_http:
        cached_http = CachedHttpClient(settings.cache_dir, client=raw_http)
        manager = CaseManager(settings, http=cached_http, session_factory=lambda _s, _p: looping)
        app = create_app(settings, manager=manager)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            cid = (await client.post("/api/cases", json={"chain": 1, "tx_hash": ronin_tx})).json()["case_id"]
            await manager.tasks[cid]
            r3_payload = json.loads(dict(looping.tool_results)["r3"])
            assert r3_payload["ok"] is False
            assert "Loop detected" in r3_payload["error"]
        await manager.aclose()


async def test_per_case_xai_key_header_reaches_only_that_case(tmp_path: Path):
    settings = _build_test_settings(tmp_path)
    ronin_tx = cases("native")["hero"]["tx_hash"]
    seen_keys: list[str] = []

    def factory(case_settings: Settings, _prompt: str) -> ScriptedSession:
        seen_keys.append(case_settings.xai_api_key)
        return ScriptedSession([ModelTurn(text="## Facts\n- Seed only [EV-01].")])

    async with httpx.AsyncClient(transport=_fixture_transport()) as raw_http:
        cached_http = CachedHttpClient(settings.cache_dir, client=raw_http)
        manager = CaseManager(settings, http=cached_http, session_factory=factory)
        app = create_app(settings, manager=manager)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            body = {"chain": 1, "tx_hash": ronin_tx}
            with_key = (await client.post("/api/cases", json=body, headers={"X-XAI-Key": " xai-from-the-ui "})).json()["case_id"]
            await manager.tasks[with_key]
            without = (await client.post("/api/cases", json=body)).json()["case_id"]
            await manager.tasks[without]
        await manager.aclose()

    assert seen_keys == ["xai-from-the-ui", "test-key"]
    assert settings.xai_api_key == "test-key"
    for path in settings.cases_dir.glob("*.jsonl"):
        assert "xai-from-the-ui" not in path.read_text(encoding="utf-8")


async def test_update_graph_drops_fields_that_belong_to_other_ops(tmp_path: Path):
    # Grok sees one flat schema for all graph ops and sometimes mixes them:
    # "from"/"to"/"node_id" on a link, "id" on a node. The call must still apply.
    settings = _build_test_settings(tmp_path)
    ronin_tx = cases("native")["hero"]["tx_hash"]
    mixed = ScriptedSession(
        [
            ModelTurn(text="Inspect", client_tool_calls=[ToolInvocation("i1", "inspect_tx", {"chain": 1, "tx_hash": ronin_tx})]),
            ModelTurn(
                text="Draw",
                client_tool_calls=[
                    ToolInvocation(
                        "g1",
                        "update_graph",
                        {
                            "ops": [
                                {"op": "link", "ev_id": "EV-01", "kind": "fact", "from": "0xa", "to": "0xb", "node_id": "1:0xa"},
                                {"op": "node", "node_id": "1:0x098b716b8aaf21512996dc57eb0615e2383e2f96", "role": "suspect", "id": "Exploiter"},
                            ]
                        },
                    )
                ],
            ),
            ModelTurn(
                text="Bad",
                client_tool_calls=[
                    ToolInvocation("g2", "update_graph", {"ops": [{"op": "link", "ev_id": "EV-01", "kind": "fact", "bogus": 1}]})
                ],
            ),
            ModelTurn(text="## Facts\n- Drawn [EV-01]."),
        ]
    )

    async with httpx.AsyncClient(transport=_fixture_transport()) as raw_http:
        cached_http = CachedHttpClient(settings.cache_dir, client=raw_http)
        manager = CaseManager(settings, http=cached_http, session_factory=lambda _s, _p: mixed)
        app = create_app(settings, manager=manager)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            cid = (await client.post("/api/cases", json={"chain": 1, "tx_hash": ronin_tx})).json()["case_id"]
            await manager.tasks[cid]
            store = manager.cases[cid]
        await manager.aclose()

    applied = json.loads(dict(mixed.tool_results)["g1"])
    assert applied["ok"] is True
    assert any("ignored from, to, node_id" in note for note in applied["ignored_fields"])
    assert any("ignored id" in note for note in applied["ignored_fields"])
    assert "EV-01" in {edge.id for edge in store.edges.values()}

    # A field no graph op knows still fails, and the error says where.
    rejected = json.loads(dict(mixed.tool_results)["g2"])
    assert rejected["ok"] is False
    assert "ops.0" in rejected["error"] and "bogus" in rejected["error"]


async def test_address_seed_and_token_budget_cap(tmp_path: Path):
    settings = Settings(
        xai_api_key="test-key",
        grok_model="grok-4.7-scripted",
        data_dir=tmp_path / "data",
        recordings_dir=tmp_path / "recordings",
        max_steps=10,
        max_tokens=500,
    )
    ronin_addr = "0x9fae13de16d34873246e48b514fc88581751533f"

    # Transport answering unbounded address explore for ronin_addr
    base_transport = _fixture_transport()
    hero_tx = capture("hero_tx")["result"]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "action=txlist&" in url and f"address={ronin_addr}" in url and "startblock=0" in url:
            return httpx.Response(
                200,
                json={
                    "status": "1",
                    "message": "OK",
                    "result": [
                        {
                            "blockNumber": str(int(hero_tx["blockNumber"], 16)),
                            "timeStamp": str(int(hero_tx["blockTimestamp"], 16)),
                            "hash": hero_tx["hash"],
                            "transactionIndex": str(int(hero_tx["transactionIndex"], 16)),
                            "from": hero_tx["from"],
                            "to": hero_tx["to"],
                            "value": str(int(hero_tx["value"], 16)),
                            "gasUsed": "21000",
                            "isError": "0",
                            "input": "0x",
                        }
                    ],
                },
            )
        return base_transport.handle_request(request)

    sess = ScriptedSession(
        [
            ModelTurn(
                text="Drawing seed transfer EV-01.",
                client_tool_calls=[
                    ToolInvocation("a1", "update_graph", {"ops": [{"op": "link", "ev_id": "EV-01", "kind": "fact"}]})
                ],
                tokens=600,  # exceeds max_tokens=500 -> next step triggers budget stop!
            ),
            ModelTurn(
                text="## Facts\n- Seed address received 500 ETH [EV-01].\n\n## Hypotheses\n- None.\n\n## Open questions\n- None."
            ),
        ]
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as raw_http:
        cached_http = CachedHttpClient(settings.cache_dir, client=raw_http)
        manager = CaseManager(settings, http=cached_http, session_factory=lambda _s, _p: sess)
        app = create_app(settings, manager=manager)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            # Missing both tx_hash and address -> 422
            assert (await client.post("/api/cases", json={"chain": 1})).status_code == 422

            res = await client.post("/api/cases", json={"chain": 1, "address": ronin_addr})
            assert res.status_code == 201
            cid = res.json()["case_id"]
            await manager.tasks[cid]

            snap = (await client.get(f"/api/cases/{cid}")).json()
            assert snap["seed_address"] == ronin_addr
            assert snap["status"] == "stopped"
            assert any(e["type"] == "error" and "Token budget" in e["data"]["message"] for e in snap["events"])
            assert len(snap["edges"]) == 1
        await manager.aclose()

