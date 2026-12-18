"""Strict typed citation verifier, markdown [EV-xx] checker, and dossier builder."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from backend.forensics.evidence import Attribution, Hypothesis, ObservedFact
from backend.forensics.swaps import VerifiedSwap
from backend.models import CaseSnapshot, CitationCheck, DossierExport, Evidence

TypedEvidence = ObservedFact | Attribution | Hypothesis | VerifiedSwap

_CITATION_RE = re.compile(r"\[(EV-[0-9]+)\]")


@dataclass(frozen=True)
class Record:
    case_id: str
    ev_id: str
    evidence: TypedEvidence


class CitationVerifier:
    """Reject free prose, unverified fields and unsupported predicates."""

    def __init__(self, case_id: str, records: Iterable[Record]):
        self.case_id = case_id
        self._records: dict[str, TypedEvidence] = {}
        for record in records:
            if (
                not case_id
                or record.case_id != case_id
                or record.ev_id in self._records
                or not re.fullmatch(r"EV-[0-9]+", record.ev_id)
                or type(record.evidence)
                not in (ObservedFact, Attribution, Hypothesis, VerifiedSwap)
            ):
                raise ValueError("Invalid, duplicate or foreign evidence")
            self._records[record.ev_id] = record.evidence

    def render(self, claims: list[dict]) -> str:
        """Render strictly from typed engine records."""
        if type(claims) is not list or not claims:
            raise ValueError("Empty dossier")
        lines: list[str] = []
        for claim in claims:
            if (
                type(claim) is not dict
                or set(claim) != {"case_id", "ev_id", "kind"}
                or claim["case_id"] != self.case_id
                or type(claim["ev_id"]) is not str
            ):
                raise ValueError("Expected only a case, evidence ID and kind")
            item = self._records.get(claim["ev_id"])
            if item is None or claim["kind"] != type(item).__name__:
                raise ValueError("Unknown evidence or unsupported assertion")
            lines.append(f"[{claim['ev_id']}] {_describe(item)}")
        return "\n".join(lines)


def _describe(item: TypedEvidence) -> str:
    if isinstance(item, VerifiedSwap):
        return (
            f"Verified THORChain swap — {item.inbound.tx_hash} "
            f"({item.inbound.amount_wei} wei) → {item.btc_txid}:{item.vout} "
            f"({item.amount_sat} sat to {item.address})"
        )
    if isinstance(item, Attribution):
        return (
            f"Attribution on chain {item.chain} for {item.address} — "
            f"{item.label} per {item.source} as of {item.as_of}"
        )
    t = item.transfer
    location = "outer" if t.internal_row is None else f"internal row {t.internal_row}"
    movement = (
        f"chain {t.chain}, {t.sender} → {t.recipient}, {t.amount_wei} wei, "
        f"{t.tx_hash} ({location})"
    )
    if isinstance(item, Hypothesis):
        score = "" if item.score is None else f", score {item.score}/100"
        balance = (
            ""
            if item.opening_wei is None
            else f", opening balance {item.opening_wei} wei"
        )
        return f"Hypothesis ({item.reason}{balance}{score}) — {movement}"
    return f"Observed transfer (opening balance 0 wei) — {movement}"


def check_markdown_citations(markdown: str, valid_ev_ids: set[str]) -> list[CitationCheck]:
    """Scan a report for [EV-xx] citations and validate exact ID membership."""
    seen: set[str] = set()
    results: list[CitationCheck] = []
    for match in _CITATION_RE.finditer(markdown or ""):
        ev_id = match.group(1)
        if ev_id in seen:
            continue
        seen.add(ev_id)
        results.append(CitationCheck(ev_id=ev_id, ok=ev_id in valid_ev_ids))
    return results


def build_dossier(
    snapshot: CaseSnapshot,
    evidences: dict[str, Evidence],
) -> DossierExport:
    """Compile a verifiable Markdown dossier and CEX freeze-request template."""
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report_md = snapshot.report.markdown if snapshot.report else "_Investigation still in progress — no final narrative report yet._"
    citations = list(snapshot.report.citations) if snapshot.report else []

    ledger_lines = [
        "| Evidence ID | Kind | Chain | Summary | Source SHA-256 |",
        "|---|---|---|---|---|",
    ]
    for ev_id in sorted(evidences.keys()):
        ev = evidences[ev_id]
        digest = ev.sources[0].sha256[:12] + "…" if ev.sources and ev.sources[0].sha256 else "n/a"
        title_clean = ev.title.replace("|", "\\|")
        ledger_lines.append(f"| `{ev.ev_id}` | `{ev.kind}` | `{ev.chain}` | {title_clean} | `{digest}` |")

    pinned_nodes = [n for n in snapshot.nodes if n.pinned]
    pinned_block = ""
    if pinned_nodes:
        rows = [
            f"- `{n.id}`"
            + (f" — **{n.label}** ({n.label_source})" if n.label else "")
            + (f" — {n.note}" if n.note else "")
            for n in pinned_nodes
        ]
        pinned_block = "\n## Investigator Pinned Entities\n\n" + "\n".join(rows) + "\n"

    seed_ref = snapshot.seed_tx or snapshot.seed_address or "n/a"
    seed_label = "Seed Transaction" if snapshot.seed_tx else "Seed Address"
    dossier_md = (
        f"# ChainSnitch Forensic Case Dossier — `{snapshot.case_id}`\n\n"
        f"- **Generated (UTC):** {generated_at}\n"
        f"- **Seed Chain:** `{snapshot.chain}`\n"
        f"- **{seed_label}:** `{seed_ref}`\n"
        f"- **Model:** `{snapshot.model}` (`{snapshot.mode}`)\n"
        f"- **Status:** `{snapshot.status}`\n"
        f"- **Verified Records:** {len(evidences)}\n\n"
        f"---\n\n"
        f"## Investigation Report\n\n"
        f"{report_md.strip()}\n"
        f"{pinned_block}\n"
        f"## Verified Evidence Ledger\n\n"
        + "\n".join(ledger_lines)
        + "\n\n---\n"
        f"_All transfer amounts, hashes, blocks and opening balances above are copied verbatim "
        f"from immutable stored API responses. Mixed-balance hops are explicitly marked as hypotheses._\n"
    )

    # CEX / Law Enforcement Freeze Request template grounded strictly in recorded facts
    fact_edges = [e for e in snapshot.edges if e.kind == "fact" and e.ev_ids]
    hyp_edges = [e for e in snapshot.edges if e.kind == "hypothesis" and e.ev_ids]
    exchange_nodes = [n for n in snapshot.nodes if n.role == "exchange"]

    tx_bullets = []
    for e in fact_edges:
        tx_bullets.append(
            f"- `[{', '.join(e.ev_ids)}]` **Observed Fact** · `{e.amount}` · `{e.from_}` → `{e.to}` "
            f"(tx `{e.tx_hash}`, block `{e.block}`, UTC `{e.timestamp}`)"
        )
    for e in hyp_edges:
        tx_bullets.append(
            f"- `[{', '.join(e.ev_ids)}]` **Hypothesis ({e.reason or 'unverified'})** · `{e.amount}` · "
            f"`{e.from_}` → `{e.to}` (tx `{e.tx_hash}`, block `{e.block}`)"
        )
    if not tx_bullets:
        for ev_id in sorted(evidences.keys()):
            ev = evidences[ev_id]
            if ev.kind in ("transfer", "swap"):
                tx_bullets.append(f"- `[{ev.ev_id}]` {ev.title} (tx `{ev.summary.get('tx_hash', 'n/a')}`)")

    target_entities = (
        "\n".join(f"- `{n.address}` — {n.label} (source: {n.label_source})" for n in exchange_nodes)
        if exchange_nodes
        else "- _[Insert target VASP / exchange deposit address identified in the evidence ledger above]_"
    )

    freeze_request = (
        f"Subject: Urgent Asset Preservation & Trace Inquiry — Case {snapshot.case_id}\n\n"
        f"To: Compliance & Law Enforcement Response Team\n"
        f"Date (UTC): {generated_at}\n"
        f"Originating Seed ({seed_label}, Chain {snapshot.chain}): {seed_ref}\n\n"
        f"1. Summary of On-Chain Trace\n"
        f"   We are investigating suspected illicit funds originating from "
        f"{seed_ref}. The following on-chain movements were captured with immutable "
        f"API snapshots:\n\n"
        + ("\n".join(tx_bullets) if tx_bullets else "- No transfers recorded yet.")
        + "\n\n2. Relevant Attributed / Exchange Addresses\n"
        + target_entities
        + "\n\n3. Requested Action\n"
        f"   Pending formal legal process, please review the referenced transaction hashes and "
        f"advise on preservation procedures per your compliance policy.\n\n"
        f"4. Evidentiary Caveat\n"
        f"   Address attributions reflect public labels with recorded snapshot dates and do not "
        f"by themselves establish customer identity or beneficial ownership. Any movement marked "
        f"'mixed_funds' or 'unknown_balance' denotes a non-zero or unestablished pre-credit balance.\n"
    )

    return DossierExport(
        case_id=snapshot.case_id,
        chain=snapshot.chain,
        seed_tx=snapshot.seed_tx,
        seed_address=snapshot.seed_address,
        generated_at=generated_at,
        markdown=dossier_md,
        freeze_request=freeze_request,
        citations=citations,
        evidence_count=len(evidences),
    )
