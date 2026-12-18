"""Single transparent Grok forensic agent loop."""

from __future__ import annotations

import json
import logging
from typing import Callable

from backend.config import Settings
from backend.forensics.labels import AttributionStore
from backend.forensics.osint import OsintClient
from backend.forensics.routescan import RoutescanClient
from backend.forensics.swaps import ThorchainClient
from backend.harness.grok_client import ModelSession, create_model_session
from backend.harness.prompt import SYSTEM_PROMPT
from backend.harness.store import CaseStore
from backend.harness.tools import ToolExecutor
from backend.harness.verifier import check_markdown_citations
from backend.models import ReportData, SteerRequest

logger = logging.getLogger(__name__)


def _format_steer_instruction(steer: SteerRequest) -> str:
    if steer.action == "deep_dive":
        return f"Investigator instruction: Deep Dive node {steer.node_id}. Prioritize exploring its transfers and leads."
    if steer.action == "prune":
        return f"Investigator instruction: Prune branch at node {steer.node_id}. Do not trace further past this node unless asked."
    if steer.action == "pin":
        return f"Investigator instruction: Node {steer.node_id} was pinned as key evidence. Make sure to highlight it in the final report."
    if steer.action == "message":
        return f"Investigator instruction: {steer.text or ''}"
    if steer.action == "answer":
        return f"Investigator answer to {steer.question_id}: {steer.text or ''}"
    return f"Investigator action: {steer.action}"


def _optional_langfuse_trace(settings: Settings, case_id: str, seed_tx: str):
    """Best-effort Langfuse trace wrapper; no-op when unconfigured or not installed."""
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return None
    try:
        from langfuse import Langfuse  # type: ignore[import-not-found]

        lf = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
        )
        return lf.trace(name="chainsnitch-case", id=case_id, metadata={"seed_tx": seed_tx})
    except Exception:
        return None


async def run_case_loop(
    store: CaseStore,
    settings: Settings,
    routescan: RoutescanClient,
    thorchain: ThorchainClient,
    labels: AttributionStore,
    *,
    osint: OsintClient | None = None,
    session_factory: Callable[[Settings, str], ModelSession] | None = None,
) -> None:
    """Execute one full ChainSnitch investigation from seed ingest to cited report."""
    executor = ToolExecutor(store, routescan, thorchain, labels, osint=osint)
    seed_ref = store.seed_tx or store.seed_address or ""
    trace = _optional_langfuse_trace(settings, store.case_id, seed_ref)
    session: ModelSession | None = None
    total_tokens = 0
    total_cost_usd = 0.0
    has_cost = False
    steps_completed = 0

    try:
        seed_payload = (
            {"tx_hash": store.seed_tx}
            if store.seed_tx
            else {"address": store.seed_address}
        )
        store.emit(
            "case_started",
            {
                "chain": store.chain,
                "seed": seed_payload,
                "goal": store.goal,
                "model": store.model,
                "mode": store.mode,
            },
        )

        # Step 0: Seed ingest before Grok's first turn so verified evidence appears immediately.
        if store.seed_tx:
            seed_outcome = await executor.execute(
                step=0,
                call_id="seed_inspect",
                tool_name="inspect_tx",
                raw_args={"chain": store.chain, "tx_hash": store.seed_tx},
            )
            seed_desc = f"Seed transaction already inspected (chain {store.chain}, tx_hash {store.seed_tx})"
        else:
            seed_outcome = await executor.execute(
                step=0,
                call_id="seed_explore",
                tool_name="explore_address",
                raw_args={
                    "chain": store.chain,
                    "address": store.seed_address,
                    "direction": "both",
                    "limit": 10,
                },
            )
            seed_desc = f"Seed address already explored (chain {store.chain}, address {store.seed_address})"

        if not seed_outcome.ok:
            store.status = "error"
            store.emit(
                "error",
                {
                    "message": f"Seed ingest failed: {seed_outcome.error}",
                    "recoverable": False,
                },
            )
            store.emit(
                "case_finished",
                {"status": "error", "steps": 0, "duration_ms": store.elapsed_ms},
            )
            return

        factory = session_factory or create_model_session
        session = factory(settings, SYSTEM_PROMPT)

        opening_prompt = (
            f"Goal: {store.goal}\n"
            f"{seed_desc}:\n"
            f"{seed_outcome.to_model_json()}\n\n"
            "Start by drawing what the seed evidence shows with update_graph, then continue investigating."
        )
        session.add_user(opening_prompt)

        recent_signatures: list[str] = []
        stopped = False

        for step in range(1, settings.max_steps + 1):
            if store.stop_requested:
                stopped = True
                break
            if store.elapsed_ms >= int(settings.case_timeout_seconds * 1000):
                store.emit(
                    "error",
                    {
                        "message": f"Case timeout ({settings.case_timeout_seconds:.0f}s) reached; finalizing report.",
                        "recoverable": True,
                    },
                )
                stopped = True
                break
            if settings.max_tokens > 0 and total_tokens >= settings.max_tokens:
                store.emit(
                    "error",
                    {
                        "message": f"Token budget ({settings.max_tokens}) reached; finalizing report.",
                        "recoverable": True,
                    },
                )
                stopped = True
                break

            steps_completed = step
            turn = await session.next_turn(allow_tools=True)
            total_tokens += turn.tokens
            if turn.cost_usd is not None:
                total_cost_usd += turn.cost_usd
                has_cost = True

            # Record xAI server-side native tool calls & web/X citations as immutable page evidence
            page_ev_ids: list[str] = []
            for cite in turn.citations:
                ev, _ = store.record_page(
                    url=cite.url,
                    title=cite.title or cite.url,
                    source_kind=cite.source_kind,
                )
                page_ev_ids.append(ev.ev_id)

            for sc in turn.server_tool_calls:
                args_dict = sc.args if isinstance(sc.args, dict) else {"raw": str(sc.args)}
                store.emit(
                    "tool_call",
                    {
                        "step": step,
                        "call_id": sc.call_id,
                        "tool": sc.name,
                        "args": args_dict,
                        "origin": "server",
                    },
                )
                matched_evs = page_ev_ids if sc.raw_type in ("web_search_tool", "x_search_tool") else []
                store.emit(
                    "tool_result",
                    {
                        "step": step,
                        "call_id": sc.call_id,
                        "tool": sc.name,
                        "ok": True,
                        "summary": (
                            f"Completed server-side {sc.name}"
                            + (f" ({len(matched_evs)} source{'s' if len(matched_evs) != 1 else ''})" if matched_evs else "")
                        ),
                        "ev_ids": matched_evs,
                    },
                )

            if trace is not None:
                try:
                    trace.span(
                        name=f"step-{step}",
                        metadata={
                            "client_tools": [c.name for c in turn.client_tool_calls],
                            "server_tools": [c.name for c in turn.server_tool_calls],
                            "tokens": turn.tokens,
                        },
                    )
                except Exception:
                    pass

            # No client-side tool calls => Grok finished and produced the Markdown report.
            if not turn.client_tool_calls:
                report_md = turn.text or "## Facts\n- Investigation completed.\n\n## Hypotheses\n- None.\n\n## Open questions\n- None."
                citations = check_markdown_citations(report_md, set(store.evidences.keys()))
                store.report = ReportData(markdown=report_md, citations=citations)
                store.emit("report", store.report.model_dump())
                store.status = "done"
                finished_data = {
                    "status": "done",
                    "steps": steps_completed,
                    "duration_ms": store.elapsed_ms,
                }
                if total_tokens:
                    finished_data["tokens"] = total_tokens
                if has_cost:
                    finished_data["cost_usd"] = round(total_cost_usd, 6)
                store.emit("case_finished", finished_data)
                return

            # Assistant text alongside tool calls is the live step thought.
            if turn.text:
                store.emit("thought", {"step": step, "text": turn.text})

            # Execute client-side tool calls in order.
            for call in turn.client_tool_calls:
                sig = f"{call.name}:{json.dumps(call.args, sort_keys=True) if isinstance(call.args, dict) else call.args}"
                recent_signatures.append(sig)
                if len(recent_signatures) >= 3 and len(set(recent_signatures[-3:])) == 1:
                    loop_err = (
                        f"Loop detected: repeated identical call to {call.name} 3 times. "
                        "Try different parameters, ask the investigator, or write the final report."
                    )
                    store.emit(
                        "tool_call",
                        {"step": step, "call_id": call.call_id, "tool": call.name, "args": call.args if isinstance(call.args, dict) else {"raw": str(call.args)}, "origin": "client"},
                    )
                    store.emit(
                        "tool_result",
                        {"step": step, "call_id": call.call_id, "tool": call.name, "ok": False, "summary": loop_err, "ev_ids": [], "error": loop_err},
                    )
                    session.add_tool_result(call.call_id, json.dumps({"ok": False, "error": loop_err}))
                    continue

                outcome = await executor.execute(step, call.call_id, call.name, call.args)
                session.add_tool_result(call.call_id, outcome.to_model_json())

                if store.stop_requested:
                    stopped = True
                    break

            if stopped:
                break

            # Drain any pending investigator steering requests before next Grok call.
            pending = store.drain_steers()
            if pending:
                if any(s.action == "stop" for s in pending):
                    stopped = True
                    break
                steer_lines = [_format_steer_instruction(s) for s in pending]
                session.add_user("\n".join(steer_lines))

        # Stopped by user or MAX_STEPS reached -> ask Grok once for a report from current evidence.
        report_md = ""
        try:
            final_turn = await session.next_turn(allow_tools=False)
            total_tokens += final_turn.tokens
            if final_turn.cost_usd is not None:
                total_cost_usd += final_turn.cost_usd
                has_cost = True
            report_md = final_turn.text
        except Exception as exc:
            logger.warning("Final stop-summary turn failed for %s: %s", store.case_id, exc)
            report_md = (
                "## Facts\n"
                + "\n".join(f"- {ev.title} [{ev.ev_id}]" for ev in store.evidences.values())
                + "\n\n## Hypotheses\n- Investigation stopped before full synthesis.\n\n## Open questions\n- Resume or Deep Dive remaining open nodes."
            )

        citations = check_markdown_citations(report_md, set(store.evidences.keys()))
        store.report = ReportData(markdown=report_md, citations=citations)
        store.emit("report", store.report.model_dump())
        store.status = "stopped"
        finished_data = {
            "status": "stopped",
            "steps": steps_completed,
            "duration_ms": store.elapsed_ms,
        }
        if total_tokens:
            finished_data["tokens"] = total_tokens
        if has_cost:
            finished_data["cost_usd"] = round(total_cost_usd, 6)
        store.emit("case_finished", finished_data)

    except Exception as exc:
        logger.exception("Case %s crashed", store.case_id)
        store.status = "error"
        store.emit("error", {"message": str(exc) or exc.__class__.__name__, "recoverable": False})
        store.emit(
            "case_finished",
            {"status": "error", "steps": steps_completed, "duration_ms": store.elapsed_ms},
        )
    finally:
        store.close_streams()
        if session is not None:
            try:
                await session.aclose()
            except Exception:
                pass
