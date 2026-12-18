"""Native EVM transfers from Routescan's Etherscan-compatible API."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.request import urlopen

from .cache import CachedHttpClient, CachedResponse, UpstreamError
from .evidence import (
    Hypothesis,
    ObservedFact,
    Transfer,
    classify,
    evm_address,
    evm_tx_hash,
    iso_from_unix,
)

ROUTESCAN_DEFAULT_BASE = "https://api.routescan.io/v2/network/mainnet/evm"


def is_empty_routescan(payload: Any) -> bool:
    """Return True strictly for Routescan's empty-list envelope, never for errors."""
    return (
        isinstance(payload, dict)
        and payload.get("status") == "0"
        and payload.get("message") == "No transactions found"
        and payload.get("result") == []
    )


def movements(
    chain: int, tx_hash: str, tx: dict, receipt: dict, internal: dict | None = None
) -> list[Transfer]:
    if not isinstance(tx, dict) or not isinstance(receipt, dict):
        raise ValueError("Missing transaction or receipt payload")
    if (
        (tx.get("hash") or "").lower() != tx_hash.lower()
        or (receipt.get("transactionHash") or "").lower() != tx_hash.lower()
        or int(tx["chainId"], 16) != chain
        or receipt.get("status") != "0x1"
        or any(
            tx.get(k) != receipt.get(k)
            for k in ("blockHash", "blockNumber", "transactionIndex", "from", "to")
        )
    ):
        raise ValueError("Inconsistent or failed transaction")

    tx_hash_norm = evm_tx_hash(tx_hash)
    block = int(tx["blockNumber"], 16)
    index = int(tx["transactionIndex"], 16)
    ts = iso_from_unix(tx.get("blockTimestamp"))
    result: list[Transfer] = []
    value = int(tx["value"], 16)
    if value:
        target = tx.get("to") or receipt.get("contractAddress")
        result.append(
            Transfer(
                chain,
                tx_hash_norm,
                block,
                index,
                evm_address(tx["from"]),
                evm_address(target),
                value,
                internal_row=None,
                timestamp=ts,
            )
        )
    if internal is not None and not is_empty_routescan(internal):
        if not isinstance(internal, dict) or internal.get("status") != "1" or not isinstance(
            internal.get("result"), list
        ):
            raise ValueError("Internal transfer lookup failed")
        for i, row in enumerate(internal["result"]):
            if (
                int(row["blockNumber"]) != block
                or (row.get("hash") or tx_hash_norm).lower() != tx_hash_norm
                or row["isError"] not in ("0", "1")
            ):
                raise ValueError("Inconsistent internal transfer")
            if row["isError"] == "1" or row["value"] == "0":
                continue
            if not re.fullmatch(r"[0-9]+", row["value"]):
                raise ValueError("Invalid internal value")
            row_ts = iso_from_unix(row.get("timeStamp")) or ts
            result.append(
                Transfer(
                    chain,
                    tx_hash_norm,
                    block,
                    index,
                    evm_address(row["from"]),
                    evm_address(row["to"]),
                    int(row["value"]),
                    internal_row=i,
                    timestamp=row_ts,
                )
            )
    return result


def balance_url(transfer: Transfer, base_url: str = ROUTESCAN_DEFAULT_BASE) -> str:
    return (
        f"{base_url}/{transfer.chain}/etherscan/api"
        f"?module=account&action=balancehistory&address={transfer.recipient}"
        f"&blockno={transfer.block - 1}"
    )


def fetch_json(url: str) -> dict:
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def _matches_isolated_normal(t: Transfer, normal: Any) -> bool:
    if not isinstance(normal, dict) or normal.get("status") != "1":
        return False
    rows = normal.get("result")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    expected = {
        "hash": t.tx_hash,
        "blockNumber": str(t.block),
        "transactionIndex": str(t.tx_index),
        "to": t.recipient,
        "from": t.sender,
        "value": str(t.amount_wei),
        "input": "0x",
        "isError": "0",
        "gasUsed": "21000",
    }
    row = rows[0]
    for k, v in expected.items():
        actual = row.get(k)
        if k in ("hash", "to", "from") and isinstance(actual, str):
            actual = actual.lower()
        if actual != v:
            return False
    return True


def _isolated_credit(
    t: Transfer, fetch: Callable[[str], dict], base_url: str = ROUTESCAN_DEFAULT_BASE
) -> bool:
    """Require one matching direct payment and no indexed internal activity."""
    base = f"{base_url}/{t.chain}/etherscan/api"
    query = (
        f"&address={t.recipient}&startblock={t.block}&endblock={t.block}"
        "&page=1&offset=2&sort=asc"
    )
    normal = fetch(base + "?module=account&action=txlist" + query)
    if not _matches_isolated_normal(t, normal):
        return False
    internal = fetch(base + "?module=account&action=txlistinternal" + query)
    return is_empty_routescan(internal)


def trace_inbound(transfer: Transfer, fetch: Callable[[str], dict] = fetch_json) -> ObservedFact | Hypothesis:
    """Use a block snapshot only when no earlier credit or debit can be seen."""
    if (
        transfer.internal_row is not None
        or not transfer.block
        or transfer.sender == transfer.recipient
    ):
        return classify(transfer, None)
    try:
        if transfer.tx_index and not _isolated_credit(transfer, fetch):
            return classify(transfer, None)
        data = fetch(balance_url(transfer))
        if (
            isinstance(data, dict)
            and data.get("status") == "1"
            and isinstance(data.get("result"), str)
            and re.fullmatch(r"[0-9]+", data["result"])
        ):
            return classify(transfer, int(data["result"]))
    except (OSError, ValueError):
        pass
    return classify(transfer, None)


@dataclass(frozen=True)
class EnrichedTransfer:
    transfer: Transfer
    classification: ObservedFact | Hypothesis
    opening_balance_wei: int | None
    sources: list[dict[str, str]]
    raw: dict[str, Any]


@dataclass(frozen=True)
class AddressPage:
    items: list[EnrichedTransfer]
    next_cursor: str | None
    total_matched: int


class RoutescanClient:
    """Async Routescan client with SHA-256 read-through caching and concurrency control."""

    def __init__(
        self,
        http: CachedHttpClient,
        base_url: str = ROUTESCAN_DEFAULT_BASE,
    ):
        self.http = http
        self.base_url = base_url.rstrip("/")

    def _api(self, chain: int, query: str) -> str:
        return f"{self.base_url}/{chain}/etherscan/api?{query}"

    @staticmethod
    def _is_cacheable_proxy(data: Any) -> bool:
        return isinstance(data, dict) and data.get("result") is not None

    @staticmethod
    def _is_cacheable_account(data: Any) -> bool:
        return isinstance(data, dict) and (data.get("status") == "1" or is_empty_routescan(data))

    async def _opening_balance(
        self, transfer: Transfer
    ) -> tuple[int | None, list[dict[str, str]], dict[str, Any]]:
        """Establish recipient opening balance before transfer, or return None."""
        if (
            transfer.is_erc20
            or transfer.internal_row is not None
            or not transfer.block
            or transfer.sender == transfer.recipient
        ):
            return None, [], {}

        sources: list[dict[str, str]] = []
        raw: dict[str, Any] = {}

        try:
            if transfer.tx_index:
                query = (
                    f"address={transfer.recipient}&startblock={transfer.block}"
                    f"&endblock={transfer.block}&page=1&offset=2&sort=asc"
                )
                normal_url = self._api(transfer.chain, f"module=account&action=txlist&{query}")
                internal_url = self._api(
                    transfer.chain, f"module=account&action=txlistinternal&{query}"
                )
                normal_resp, internal_resp = await asyncio.gather(
                    self.http.get_json(normal_url, cache_predicate=self._is_cacheable_account),
                    self.http.get_json(internal_url, cache_predicate=self._is_cacheable_account),
                )
                sources.append(normal_resp.to_source_dict())
                sources.append(internal_resp.to_source_dict())
                raw["same_block_normal"] = normal_resp.data
                raw["same_block_internal"] = internal_resp.data
                if not _matches_isolated_normal(transfer, normal_resp.data) or not is_empty_routescan(
                    internal_resp.data
                ):
                    return None, sources, raw

            bal_url = balance_url(transfer, self.base_url)
            bal_resp = await self.http.get_json(
                bal_url, cache_predicate=self._is_cacheable_account
            )
            sources.append(bal_resp.to_source_dict())
            raw["recipient_balance_before"] = bal_resp.data
            data = bal_resp.data
            if (
                isinstance(data, dict)
                and data.get("status") == "1"
                and isinstance(data.get("result"), str)
                and re.fullmatch(r"[0-9]+", data["result"])
            ):
                return int(data["result"]), sources, raw
        except (UpstreamError, ValueError):
            pass

        return None, sources, raw

    async def inspect_tx(self, chain: int, tx_hash: str) -> list[EnrichedTransfer]:
        if chain not in (1, 43114):
            raise ValueError(f"Unsupported chain: {chain}. Use 1 (Ethereum) or 43114 (Avalanche).")
        tx_hash_norm = evm_tx_hash(tx_hash)

        tx_url = self._api(chain, f"module=proxy&action=eth_getTransactionByHash&txhash={tx_hash_norm}")
        receipt_url = self._api(
            chain, f"module=proxy&action=eth_getTransactionReceipt&txhash={tx_hash_norm}"
        )
        internal_url = self._api(
            chain, f"module=account&action=txlistinternal&txhash={tx_hash_norm}"
        )

        tx_resp, receipt_resp, internal_resp = await asyncio.gather(
            self.http.get_json(tx_url, cache_predicate=self._is_cacheable_proxy),
            self.http.get_json(receipt_url, cache_predicate=self._is_cacheable_proxy),
            self.http.get_json(internal_url, cache_predicate=self._is_cacheable_account),
        )

        tx_obj = tx_resp.data.get("result") if isinstance(tx_resp.data, dict) else None
        receipt_obj = receipt_resp.data.get("result") if isinstance(receipt_resp.data, dict) else None
        if not tx_obj:
            raise ValueError(f"Transaction {tx_hash_norm} not found on chain {chain}")
        if not receipt_obj:
            raise ValueError(f"Receipt for {tx_hash_norm} not found on chain {chain}")
        if receipt_obj.get("status") != "0x1":
            raise ValueError(f"Transaction {tx_hash_norm} reverted or failed (status={receipt_obj.get('status')})")

        transfers = movements(chain, tx_hash_norm, tx_obj, receipt_obj, internal_resp.data)

        base_sources = [tx_resp.to_source_dict(), receipt_resp.to_source_dict()]
        if not is_empty_routescan(internal_resp.data):
            base_sources.append(internal_resp.to_source_dict())

        async def enrich_one(t: Transfer) -> EnrichedTransfer:
            opening, bal_sources, bal_raw = await self._opening_balance(t)
            cls = classify(t, opening)
            raw_bundle: dict[str, Any] = {
                "transaction": tx_resp.data,
                "receipt": receipt_resp.data,
            }
            if t.internal_row is not None:
                raw_bundle["internal_transfers"] = internal_resp.data
            raw_bundle.update(bal_raw)
            return EnrichedTransfer(
                transfer=t,
                classification=cls,
                opening_balance_wei=opening,
                sources=base_sources + bal_sources,
                raw=raw_bundle,
            )

        return list(await asyncio.gather(*(enrich_one(t) for t in transfers)))

    async def explore_address(
        self,
        chain: int,
        address: str,
        *,
        direction: str = "both",
        from_block: int | None = None,
        to_block: int | None = None,
        limit: int = 10,
        cursor: str | None = None,
        include_erc20: bool = False,
    ) -> AddressPage:
        if chain not in (1, 43114):
            raise ValueError(f"Unsupported chain: {chain}. Use 1 (Ethereum) or 43114 (Avalanche).")
        addr = evm_address(address)
        if direction not in ("in", "out", "both"):
            raise ValueError("direction must be 'in', 'out', or 'both'")
        limit = max(1, min(int(limit), 25))
        offset_idx = 0
        if cursor is not None:
            if not re.fullmatch(r"[0-9]+", str(cursor)):
                raise ValueError("cursor must be a non-negative integer string")
            offset_idx = int(cursor)

        start = 0 if from_block is None else max(0, int(from_block))
        end = 999_999_999 if to_block is None else int(to_block)
        if end < start:
            raise ValueError("to_block must be >= from_block")

        # Fetch enough rows from Routescan to cover offset + limit cleanly (up to 100 per call).
        fetch_window = min(max(offset_idx + limit + 25, 100), 1000)
        normal_url = self._api(
            chain,
            f"module=account&action=txlist&address={addr}"
            f"&startblock={start}&endblock={end}&page=1&offset={fetch_window}&sort=asc",
        )
        internal_url = self._api(
            chain,
            f"module=account&action=txlistinternal&address={addr}"
            f"&startblock={start}&endblock={end}&page=1&offset={fetch_window}&sort=asc",
        )

        normal_resp, internal_resp = await asyncio.gather(
            self.http.get_json(normal_url, cache_predicate=self._is_cacheable_account),
            self.http.get_json(internal_url, cache_predicate=self._is_cacheable_account),
        )

        normal_rows = self._extract_list(normal_resp, "txlist")
        internal_rows = self._extract_list(internal_resp, "txlistinternal")

        token_resp: CachedResponse | None = None
        token_rows: list[dict[str, Any]] = []
        if include_erc20:
            token_url = self._api(
                chain,
                f"module=account&action=tokentx&address={addr}"
                f"&startblock={start}&endblock={end}&page=1&offset={fetch_window}&sort=asc",
            )
            token_resp = await self.http.get_json(
                token_url, cache_predicate=self._is_cacheable_account
            )
            token_rows = self._extract_list(token_resp, "tokentx")

        candidates: list[tuple[Transfer, CachedResponse, dict[str, Any]]] = []

        for row in normal_rows:
            if row.get("isError") == "1":
                continue
            raw_val = str(row.get("value", "0"))
            if not re.fullmatch(r"[0-9]+", raw_val) or raw_val == "0":
                continue
            target = row.get("to") or row.get("contractAddress")
            if not target or not row.get("from"):
                continue
            try:
                sender = evm_address(row["from"])
                recipient = evm_address(target)
                h = evm_tx_hash(row["hash"])
                blk = int(row["blockNumber"])
                tx_idx = int(row.get("transactionIndex", 0))
            except (KeyError, ValueError):
                continue
            if not self._matches_direction(addr, sender, recipient, direction):
                continue
            t = Transfer(
                chain=chain,
                tx_hash=h,
                block=blk,
                tx_index=tx_idx,
                sender=sender,
                recipient=recipient,
                amount_wei=int(raw_val),
                internal_row=None,
                timestamp=iso_from_unix(row.get("timeStamp")),
            )
            candidates.append((t, normal_resp, row))

        # Track per-tx internal row counters for stable keys
        per_tx_internal_idx: dict[str, int] = {}
        for row in internal_rows:
            if row.get("isError") == "1":
                continue
            raw_val = str(row.get("value", "0"))
            if not re.fullmatch(r"[0-9]+", raw_val) or raw_val == "0":
                continue
            if not row.get("from") or not row.get("to") or not row.get("hash"):
                continue
            try:
                sender = evm_address(row["from"])
                recipient = evm_address(row["to"])
                h = evm_tx_hash(row["hash"])
                blk = int(row["blockNumber"])
                tx_idx = int(row.get("transactionIndex") or 0)
            except (KeyError, ValueError):
                continue
            row_i = per_tx_internal_idx.get(h, 0)
            per_tx_internal_idx[h] = row_i + 1
            if not self._matches_direction(addr, sender, recipient, direction):
                continue
            t = Transfer(
                chain=chain,
                tx_hash=h,
                block=blk,
                tx_index=tx_idx,
                sender=sender,
                recipient=recipient,
                amount_wei=int(raw_val),
                internal_row=row_i,
                timestamp=iso_from_unix(row.get("timeStamp")),
            )
            candidates.append((t, internal_resp, row))

        if token_resp is not None and token_rows:
            per_tx_erc20_idx: dict[str, int] = {}
            for row in token_rows:
                raw_val = str(row.get("value", "0"))
                if not re.fullmatch(r"[0-9]+", raw_val) or raw_val == "0":
                    continue
                if not row.get("from") or not row.get("to") or not row.get("hash") or not row.get("contractAddress"):
                    continue
                try:
                    sender = evm_address(row["from"])
                    recipient = evm_address(row["to"])
                    token_contract = evm_address(row["contractAddress"])
                    h = evm_tx_hash(row["hash"])
                    blk = int(row["blockNumber"])
                    tx_idx = int(row.get("transactionIndex") or 0)
                    dec = int(row.get("tokenDecimal") or 18)
                except (KeyError, ValueError):
                    continue
                row_i = per_tx_erc20_idx.get(h, 0)
                per_tx_erc20_idx[h] = row_i + 1
                if not self._matches_direction(addr, sender, recipient, direction):
                    continue
                t = Transfer(
                    chain=chain,
                    tx_hash=h,
                    block=blk,
                    tx_index=tx_idx,
                    sender=sender,
                    recipient=recipient,
                    amount_wei=int(raw_val),
                    internal_row=row_i,
                    timestamp=iso_from_unix(row.get("timeStamp")),
                    token_contract=token_contract,
                    token_symbol=row.get("tokenSymbol"),
                    token_decimals=dec,
                )
                candidates.append((t, token_resp, row))

        candidates.sort(
            key=lambda item: (
                item[0].block,
                item[0].tx_index,
                -1 if item[0].internal_row is None else item[0].internal_row,
                item[0].tx_hash,
            )
        )

        total_matched = len(candidates)
        page_slice = candidates[offset_idx : offset_idx + limit]
        next_cursor = (
            str(offset_idx + limit) if (offset_idx + limit) < total_matched else None
        )

        async def enrich_row(
            entry: tuple[Transfer, CachedResponse, dict[str, Any]]
        ) -> EnrichedTransfer:
            t, list_resp, raw_row = entry
            opening, bal_sources, bal_raw = await self._opening_balance(t)
            cls = classify(t, opening)
            raw_bundle: dict[str, Any] = {"transfer_row": raw_row}
            raw_bundle.update(bal_raw)
            return EnrichedTransfer(
                transfer=t,
                classification=cls,
                opening_balance_wei=opening,
                sources=[list_resp.to_source_dict()] + bal_sources,
                raw=raw_bundle,
            )

        enriched = list(await asyncio.gather(*(enrich_row(entry) for entry in page_slice)))
        return AddressPage(items=enriched, next_cursor=next_cursor, total_matched=total_matched)

    @staticmethod
    def _extract_list(resp: CachedResponse, action: str) -> list[dict[str, Any]]:
        data = resp.data
        if is_empty_routescan(data):
            return []
        if not isinstance(data, dict) or data.get("status") != "1" or not isinstance(
            data.get("result"), list
        ):
            msg = data.get("result") if isinstance(data, dict) else "unexpected payload"
            raise UpstreamError(f"Routescan {action} failed: {msg}")
        return data["result"]

    @staticmethod
    def _matches_direction(addr: str, sender: str, recipient: str, direction: str) -> bool:
        if direction == "in":
            return recipient == addr
        if direction == "out":
            return sender == addr
        return sender == addr or recipient == addr
