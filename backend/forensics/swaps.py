"""Conservative matcher & async client for native ETH -> BTC THORChain swaps."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .cache import CachedHttpClient
from .evidence import Transfer, evm_tx_hash, iso_from_unix, units
from .routescan import RoutescanClient

MIDGARD_DEFAULT_BASE = "https://gateway.liquify.com/chain/thorchain_midgard/v2"
MEMPOOL_DEFAULT_BASE = "https://mempool.space/api"


@dataclass(frozen=True)
class VerifiedSwap:
    inbound: Transfer
    btc_txid: str
    vout: int
    address: str
    amount_sat: int
    btc_block: int | None = None
    btc_timestamp: str | None = None

    def __post_init__(self):
        if not units(self.amount_sat) or not re.fullmatch(
            r"[a-f0-9]{64}", self.btc_txid
        ):
            raise ValueError("Invalid BTC output")
        units(self.vout)

    @property
    def dedup_key(self) -> str:
        return f"swap:1:{self.inbound.tx_hash}:btc:{self.btc_txid}:{self.vout}"


def match_swap(inbound: Transfer, midgard: dict, bitcoin: dict) -> VerifiedSwap | None:
    """Return no link for ambiguous, missing or unconfirmed evidence."""
    if inbound.chain != 1 or inbound.internal_row is not None:
        return None
    try:
        (action,) = midgard["actions"]
        if action["type"] != "swap" or action["status"] != "success":
            return None
        (src,) = action["in"]
        (dst,) = action["out"]
        (eth,) = src["coins"]
        (btc,) = dst["coins"]
        memo = action["metadata"]["swap"]["memo"]
        memo_parts = memo.split(":")
        if (
            src["txID"].lower() != inbound.tx_hash[2:]
            or src["address"].lower() != inbound.sender
            or eth["asset"] != "ETH.ETH"
            or btc["asset"] != "BTC.BTC"
            or not re.fullmatch(r"[0-9]+", eth["amount"])
            or not re.fullmatch(r"[0-9]+", btc["amount"])
            or int(eth["amount"]) * 10**10 != inbound.amount_wei
            or dst["txID"].lower() != bitcoin["txid"]
            or bitcoin["status"]["confirmed"] is not True
            or not dst["address"]
            or len(memo_parts) < 3
            or memo_parts[2] != dst["address"]
        ):
            return None
        # Midgard uses 8 decimal places here. Only the matching output counts.
        (index,) = (
            i
            for i, out in enumerate(bitcoin["vout"])
            if out.get("scriptpubkey_address") == dst["address"]
            and units(out["value"]) == int(btc["amount"])
        )
        status = bitcoin.get("status") or {}
        btc_block = status.get("block_height") if isinstance(status.get("block_height"), int) else None
        btc_ts = iso_from_unix(status.get("block_time"))
        return VerifiedSwap(
            inbound=inbound,
            btc_txid=bitcoin["txid"],
            vout=index,
            address=dst["address"],
            amount_sat=int(btc["amount"]),
            btc_block=btc_block,
            btc_timestamp=btc_ts,
        )
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SwapCheckResult:
    status: str  # "verified" | "unresolved"
    swap: VerifiedSwap | None
    reason: str
    sources: list[dict[str, str]]
    raw: dict[str, Any]


class ThorchainClient:
    """Verify an Ethereum tx against THORChain Midgard and Mempool.space."""

    def __init__(
        self,
        http: CachedHttpClient,
        routescan: RoutescanClient,
        midgard_base_url: str = MIDGARD_DEFAULT_BASE,
        mempool_base_url: str = MEMPOOL_DEFAULT_BASE,
    ):
        self.http = http
        self.routescan = routescan
        self.midgard_base_url = midgard_base_url.rstrip("/")
        self.mempool_base_url = mempool_base_url.rstrip("/")

    async def check_eth_to_btc_swap(self, tx_hash: str) -> SwapCheckResult:
        tx_hash_norm = evm_tx_hash(tx_hash)
        enriched_list = await self.routescan.inspect_tx(1, tx_hash_norm)
        outer_items = [e for e in enriched_list if e.transfer.internal_row is None]
        if len(outer_items) != 1:
            return SwapCheckResult(
                status="unresolved",
                swap=None,
                reason="Expected a single non-zero native outer ETH transfer for THORChain swap verification.",
                sources=[],
                raw={},
            )

        inbound_item = outer_items[0]
        midgard_url = f"{self.midgard_base_url}/actions?txid={tx_hash_norm[2:].upper()}"
        midgard_resp = await self.http.get_json(midgard_url)
        sources = list(inbound_item.sources) + [midgard_resp.to_source_dict()]
        raw: dict[str, Any] = {
            "inbound_tx": inbound_item.raw,
            "midgard": midgard_resp.data,
        }

        actions = (midgard_resp.data or {}).get("actions") if isinstance(midgard_resp.data, dict) else None
        if not isinstance(actions, list) or len(actions) != 1:
            return SwapCheckResult(
                status="unresolved",
                swap=None,
                reason="Midgard did not return a single unambiguous swap action for this transaction.",
                sources=sources,
                raw=raw,
            )

        action = actions[0]
        if action.get("type") != "swap" or action.get("status") != "success":
            return SwapCheckResult(
                status="unresolved",
                swap=None,
                reason=f"Midgard action is not a completed swap (type={action.get('type')}, status={action.get('status')}).",
                sources=sources,
                raw=raw,
            )

        outs = action.get("out") or []
        if len(outs) != 1 or not outs[0].get("txID"):
            return SwapCheckResult(
                status="unresolved",
                swap=None,
                reason="Midgard action does not contain a single outbound BTC transaction ID.",
                sources=sources,
                raw=raw,
            )

        btc_txid = str(outs[0]["txID"]).lower()
        if not re.fullmatch(r"[a-f0-9]{64}", btc_txid):
            return SwapCheckResult(
                status="unresolved",
                swap=None,
                reason="Outbound transaction ID is not a valid 64-hex Bitcoin txid.",
                sources=sources,
                raw=raw,
            )

        btc_url = f"{self.mempool_base_url}/tx/{btc_txid}"
        btc_resp = await self.http.get_json(btc_url)
        sources.append(btc_resp.to_source_dict())
        raw["bitcoin_tx"] = btc_resp.data

        verified = match_swap(inbound_item.transfer, midgard_resp.data, btc_resp.data)
        if verified is None:
            return SwapCheckResult(
                status="unresolved",
                swap=None,
                reason="Memo destination, exact asset amounts, or confirmed Bitcoin output did not strictly match.",
                sources=sources,
                raw=raw,
            )

        return SwapCheckResult(
            status="verified",
            swap=verified,
            reason="Verified ETH -> BTC THORChain swap with matching memo and confirmed Bitcoin output.",
            sources=sources,
            raw=raw,
        )
