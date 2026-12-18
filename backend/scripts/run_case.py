"""CLI tool to verify live on-chain data, warm cache for presets, or run a live Grok case.

Usage:
  .venv/bin/python -m backend.scripts.run_case --warm-presets
  .venv/bin/python -m backend.scripts.run_case --chain 1 --tx 0x4779... --live
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from backend.api.app import REFERENCE_CASES
from backend.config import get_settings
from backend.forensics.cache import CachedHttpClient
from backend.forensics.evidence import evm_address, evm_tx_hash
from backend.forensics.labels import AttributionStore
from backend.forensics.osint import OsintClient
from backend.forensics.routescan import RoutescanClient
from backend.forensics.swaps import ThorchainClient
from backend.harness.agent import run_case_loop
from backend.harness.store import CaseStore
from backend.harness.verifier import build_dossier


async def warm_presets() -> None:
    """Run real live API calls against Routescan, Midgard & Mempool.space for all 3 reference cases."""
    settings = get_settings()
    http = CachedHttpClient(
        settings.cache_dir,
        timeout=settings.http_timeout_seconds,
        max_concurrency=settings.http_max_concurrency,
    )
    routescan = RoutescanClient(http, settings.routescan_base_url)
    thorchain = ThorchainClient(
        http, routescan, settings.midgard_base_url, settings.mempool_base_url
    )
    labels = AttributionStore.from_file(settings.labels_path)

    try:
        print("=== 1. Ronin Bridge Exploit (Ethereum, chain 1) ===")
        ronin_seed = REFERENCE_CASES[0].tx_hash
        seed_items = await routescan.inspect_tx(1, ronin_seed)
        for item in seed_items:
            t = item.transfer
            attr = labels.lookup(1, t.sender)
            print(
                f"  Seed: {t.amount_display} {t.sender} ({attr.label if attr else 'unlabeled'}) "
                f"-> {t.recipient} | opening_balance_wei={item.opening_balance_wei} "
                f"| class={type(item.classification).__name__}"
            )
        recipient = seed_items[0].transfer.recipient
        page1 = await routescan.explore_address(
            1, recipient, direction="both", from_block=14472042, to_block=14474042, limit=25
        )
        print(
            f"  Explore {recipient} [14472042..14474042]: page1={len(page1.items)}/{page1.total_matched}, "
            f"next_cursor={page1.next_cursor}"
        )
        for it in page1.items[:5]:
            t = it.transfer
            print(
                f"    blk {t.block}: {t.amount_display} {t.sender[:10]}.. -> {t.recipient[:10]}.. "
                f"| opening={it.opening_balance_wei} ({type(it.classification).__name__})"
            )
        if page1.next_cursor:
            page2 = await routescan.explore_address(
                1,
                recipient,
                direction="both",
                from_block=14472042,
                to_block=14474042,
                limit=25,
                cursor=page1.next_cursor,
            )
            mixed = [
                it
                for it in page2.items
                if it.transfer.tx_hash
                == "0xb4a10ba6d65564b7c16301c160d6cc20c302930372bbc7b6ae8b6c7c00e6329b"
            ]
            print(
                f"  Page 2 ({len(page2.items)} rows): found 750 ETH mixed deposit={bool(mixed)}"
            )
            if mixed:
                m = mixed[0]
                print(
                    f"    750 ETH deposit: opening_balance_wei={m.opening_balance_wei}, "
                    f"reason={getattr(m.classification, 'reason', None)}"
                )

        print("\n=== 2. Stars Arena Exploit (Avalanche C-Chain, chain 43114) ===")
        stars_seed = REFERENCE_CASES[1].tx_hash
        stars_items = await routescan.inspect_tx(43114, stars_seed)
        print(f"  Movements found: {len(stars_items)}")
        if stars_items:
            last = stars_items[-1]
            attr = labels.lookup(43114, last.transfer.recipient)
            print(
                f"  Final drain (row {last.transfer.internal_row}): {last.transfer.amount_display} "
                f"-> {last.transfer.recipient} ({attr.label if attr else 'unlabeled'}) "
                f"| opening={last.opening_balance_wei} ({getattr(last.classification, 'reason', None)})"
            )

        print("\n=== 3. THORChain Cross-Chain Swap (Ethereum -> Bitcoin) ===")
        swap_seed = REFERENCE_CASES[2].tx_hash
        swap_res = await thorchain.check_eth_to_btc_swap(swap_seed)
        print(f"  Status: {swap_res.status} — {swap_res.reason}")
        if swap_res.swap:
            s = swap_res.swap
            print(
                f"  Verified: {s.inbound.amount_display} ({s.inbound.tx_hash[:12]}..) "
                f"-> {s.amount_sat:,} sat BTC ({s.address}, {s.btc_txid[:12]}..:{s.vout})"
            )

        cached_files = list(settings.cache_dir.glob("*.json"))
        print(f"\nCache warm complete: {len(cached_files)} SHA-256 cached API snapshots in {settings.cache_dir}")
    finally:
        await http.aclose()


async def run_live_case(
    chain: int,
    tx_hash: str | None,
    goal: str,
    save_recording: str | None = None,
    *,
    address: str | None = None,
    title: str | None = None,
) -> None:
    settings = get_settings()
    http = CachedHttpClient(
        settings.cache_dir,
        timeout=settings.http_timeout_seconds,
        max_concurrency=settings.http_max_concurrency,
    )
    routescan = RoutescanClient(http, settings.routescan_base_url)
    thorchain = ThorchainClient(
        http, routescan, settings.midgard_base_url, settings.mempool_base_url
    )
    labels = AttributionStore.from_file(settings.labels_path)
    osint = OsintClient(settings)
    tx_norm = evm_tx_hash(tx_hash) if tx_hash else None
    addr_norm = evm_address(address) if address else None
    ref = tx_norm or addr_norm or "case"
    case_id = f"live-{save_recording or ref[2:10]}"
    store = CaseStore(
        case_id=case_id,
        chain=chain,  # type: ignore[arg-type]
        seed_tx=tx_norm,
        seed_address=addr_norm,
        goal=goal,
        model=settings.grok_model,
        mode="live",
        labels=labels,
        jsonl_path=settings.cases_dir / f"{case_id}.jsonl",
    )

    try:
        await run_case_loop(store, settings, routescan, thorchain, labels, osint=osint)
        snap = store.snapshot()
        print(
            f"\nCase {case_id} finished: status={snap.status}, nodes={len(snap.nodes)}, "
            f"edges={len(snap.edges)}, evidence={len(snap.evidence)}, events={len(snap.events)}"
        )
        for edge in snap.edges:
            print(
                f"  EDGE [{edge.id}] {edge.kind} ({edge.reason or 'observed'}): "
                f"{edge.amount or '(no amount)'} {edge.from_} -> {edge.to}"
            )
        if snap.report:
            bad = [c.ev_id for c in snap.report.citations if not c.ok]
            print(f"  Citations: {len(snap.report.citations)} total, bad={bad}")
            print("\n--- REPORT ---")
            print(snap.report.markdown)

        dossier = build_dossier(snap, store.evidences)
        print(f"Dossier generated ({len(dossier.markdown)} chars, {dossier.evidence_count} evidence records).")

        if save_recording and snap.status == "done" and tx_norm:
            settings.recordings_dir.mkdir(parents=True, exist_ok=True)
            out_path = settings.recordings_dir / f"{save_recording}.json"
            steps = max((e.data.get("step", 0) for e in snap.events if isinstance(e.data, dict)), default=0)
            rec_events = []
            for e in snap.events:
                dumped = e.model_dump(by_alias=True, exclude_none=True)
                if dumped["type"] == "case_started":
                    dumped["data"]["mode"] = "replay"
                rec_events.append(dumped)
            recording = {
                "info": {
                    "name": save_recording,
                    "title": title or goal[:80],
                    "chain": chain,
                    "seed_tx": tx_norm,
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                    "model": settings.grok_model,
                    "steps": steps,
                },
                "events": rec_events,
            }
            out_path.write_text(json.dumps(recording, indent=2) + "\n", encoding="utf-8")
            print(f"Saved real recording to {out_path}")
    finally:
        await http.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="ChainSnitch live verification & runner")
    parser.add_argument("--warm-presets", action="store_true", help="Verify & cache all 3 reference cases against live on-chain APIs")
    parser.add_argument("--chain", type=int, choices=[1, 43114], help="Seed chain ID (1 or 43114)")
    parser.add_argument("--tx", type=str, help="Seed transaction hash")
    parser.add_argument("--address", type=str, help="Seed EVM address")
    parser.add_argument("--goal", type=str, default="Trace the funds from this seed and report facts vs hypotheses.")
    parser.add_argument("--title", type=str, default=None, help="Recording title")
    parser.add_argument("--save-recording", type=str, default=None, help="Optional recording name under recordings/<name>.json")
    args = parser.parse_args()

    if args.warm_presets:
        asyncio.run(warm_presets())
    elif args.chain and (args.tx or args.address):
        asyncio.run(
            run_live_case(
                args.chain,
                args.tx,
                args.goal,
                args.save_recording,
                address=args.address,
                title=args.title,
            )
        )
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
