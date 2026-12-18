"""Small offline replay of the Ronin branch. Run with python -m evals.replay."""

import hashlib
import json
from pathlib import Path

from backend.forensics.routescan import movements, trace_inbound
from backend.harness.verifier import CitationVerifier, Record

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())


def cases(name):
    return json.loads((ROOT / "evals" / "cases" / f"{name}.json").read_text())


def capture(name):
    raw = (FIXTURES / f"{name}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST[name]["sha256"]:
        raise ValueError(f"Capture mismatch for {name}")
    return json.loads(raw)


def offline(url):
    (name,) = [key for key, entry in MANIFEST.items() if entry["source"] == url]
    return capture(name)


def read_transfers(name, seed):
    tx = capture(name + "_tx")["result"]
    receipt = capture(name + "_receipt")["result"]
    internal = None
    if name in ("stars", "ronin", "euler"):
        if not MANIFEST[name]["source"].endswith("txhash=" + seed["tx_hash"]):
            raise ValueError("Internal rows belong to a different transaction")
        internal = capture(name)
    return movements(seed["chain"], seed["tx_hash"], tx, receipt, internal)


def replay_hero():
    seeds = cases("native")
    records = []
    for i, name in enumerate(("hero", "outgoing", "mixed"), 1):
        (transfer,) = read_transfers(name, seeds[name])
        edge = trace_inbound(transfer, offline)
        records.append(Record("ronin-branch", f"EV-{i:02}", edge))
    verifier = CitationVerifier("ronin-branch", records)
    return verifier.render(
        [
            {"case_id": "ronin-branch", "ev_id": "EV-01", "kind": "ObservedFact"},
            {"case_id": "ronin-branch", "ev_id": "EV-02", "kind": "ObservedFact"},
            {"case_id": "ronin-branch", "ev_id": "EV-03", "kind": "Hypothesis"},
        ]
    )


if __name__ == "__main__":
    print(replay_hero())
