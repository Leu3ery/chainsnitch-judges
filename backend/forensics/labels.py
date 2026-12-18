"""Sourced address attribution store (OFAC SDN + Etherscan + Avalanche labels)."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from .evidence import Attribution, evm_address

_CURRENCY_TO_CHAIN: dict[str, int | str] = {
    "ETH": 1,
    "AVAX": 43114,
    "BTC": "btc",
    "XBT": "btc",
}


class AttributionStore:
    """Read-only lookup table for sourced address labels. Untrusted text never writes here."""

    def __init__(self, entries: list[Attribution] | None = None):
        self._by_key: dict[tuple[int | str, str], Attribution] = {}
        for entry in entries or []:
            self._by_key[(entry.chain, entry.address)] = entry

    @classmethod
    def from_file(cls, path: Path, tagpacks_dir: Path | None = None) -> AttributionStore:
        entries_map: dict[tuple[int | str, str], Attribution] = {}
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            for item in raw:
                chain = item["chain"]
                address = (
                    evm_address(item["address"])
                    if chain in (1, 43114)
                    else str(item["address"]).strip()
                )
                tags = tuple(str(t) for t in (item.get("tags") or []) if str(t).strip())
                entries_map[(chain, address)] = Attribution(
                    chain=chain,
                    address=address,
                    label=str(item["label"]),
                    source=str(item["source"]),
                    as_of=str(item["date"]),
                    tags=tags,
                )

        # Overlay GraphSense TagPack YAML files from the same data directory (or explicit dir)
        pack_dir = tagpacks_dir if tagpacks_dir is not None else path.parent
        if pack_dir.exists():
            for yaml_path in sorted(pack_dir.glob("*.yaml")):
                for attr in cls.parse_tagpack_yaml(yaml_path):
                    existing = entries_map.get((attr.chain, attr.address))
                    if existing is not None:
                        merged_tags = tuple(sorted(set(existing.tags) | set(attr.tags)))
                        entries_map[(attr.chain, attr.address)] = Attribution(
                            chain=attr.chain,
                            address=attr.address,
                            label=attr.label or existing.label,
                            source=existing.source if attr.source in existing.source else f"{attr.source} | {existing.source}",
                            as_of=attr.as_of or existing.as_of,
                            tags=merged_tags,
                        )
                    else:
                        entries_map[(attr.chain, attr.address)] = attr

        return cls(list(entries_map.values()))

    @classmethod
    def parse_tagpack_yaml(cls, path: Path) -> list[Attribution]:
        """Parse a GraphSense TagPack YAML file into sourced Attribution records."""
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("tags"), list):
            return []
        default_currency = str(doc.get("currency") or "").upper()
        default_source = str(doc.get("source") or f"GraphSense TagPack: {path.name}")
        default_lastmod = str(doc.get("lastmod") or "2026-12-18")
        out: list[Attribution] = []
        for item in doc["tags"]:
            if not isinstance(item, dict) or not item.get("address") or not item.get("label"):
                continue
            currency = str(item.get("currency") or default_currency).upper()
            chain = _CURRENCY_TO_CHAIN.get(currency)
            if chain is None:
                continue
            try:
                address = (
                    evm_address(str(item["address"]))
                    if chain in (1, 43114)
                    else str(item["address"]).strip()
                )
            except ValueError:
                continue
            raw_tags = list(item.get("tags") or [])
            if item.get("category"):
                raw_tags.append(str(item["category"]))
            tags = tuple(sorted({str(t).strip() for t in raw_tags if str(t).strip()}))
            source = str(item.get("source") or default_source)
            as_of = str(item.get("lastmod") or default_lastmod)
            out.append(
                Attribution(
                    chain=chain,
                    address=address,
                    label=str(item["label"]).strip(),
                    source=source,
                    as_of=as_of,
                    tags=tags,
                )
            )
        return out

    def __len__(self) -> int:
        return len(self._by_key)

    def lookup(self, chain: int | str, address: str) -> Attribution | None:
        try:
            key_addr = evm_address(address) if chain in (1, 43114) else address.strip()
        except ValueError:
            return None
        return self._by_key.get((chain, key_addr))

    def infer_role(self, attr: Attribution | None) -> str | None:
        if attr is None:
            return None
        tags = {t.lower() for t in attr.tags}
        label_l = attr.label.lower()
        if any(k in tags for k in ("mixer", "tornado-cash")) or "tornado" in label_l:
            return "mixer"
        if any(k in tags for k in ("bridge", "cross-chain", "thorchain")) or "bridge" in label_l or "thorchain" in label_l:
            if "exploiter" not in label_l and "hacker" not in label_l:
                return "bridge"
        if any(k in tags for k in ("exploiter", "heist", "phish-hack", "scam", "ofac-sanctioned", "ofac-sanctions-lists")) or any(
            k in label_l for k in ("exploiter", "hacker", "heist", "sanctioned")
        ):
            return "suspect"
        if any(k in tags for k in ("exchange", "binance", "coinbase", "kraken", "okx", "bybit", "kucoin", "bitfinex", "gemini", "gate-io", "huobi")) or any(
            k in label_l for k in ("binance", "coinbase", "kraken", "okx", "bybit", "kucoin", "bitfinex", "exchange")
        ):
            return "exchange"
        return None
