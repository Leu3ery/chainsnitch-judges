import pytest

from backend.forensics.evidence import Attribution, evm_address
from backend.forensics.routescan import balance_url, movements, trace_inbound
from backend.forensics.swaps import match_swap
from backend.harness.verifier import CitationVerifier, Record
from evals.replay import MANIFEST, capture, cases, offline, read_transfers, replay_hero


def test_all_snapshots_have_provenance_and_match_digests():
    for name, metadata in MANIFEST.items():
        assert metadata["source"].startswith("https://")
        assert metadata["saved_utc"]
        assert capture(name)


@pytest.mark.parametrize("name,seed", cases("native").items())
def test_native_case(name, seed):
    transfers = read_transfers(name, seed)
    assert sum(t.internal_row is not None for t in transfers) == seed["internal_rows"]
    t = transfers[-1]
    assert (t.block, t.sender, t.recipient, t.amount_wei) == (
        seed["block"],
        seed["sender"],
        seed["recipient"],
        seed["amount_wei"],
    )
    edge = trace_inbound(t, offline)
    assert type(edge).__name__ == seed["kind"]
    if name == "mixed":
        assert edge.reason == "mixed_funds"
        assert edge.opening_wei == seed["opening_wei"]
    elif seed["kind"] == "Hypothesis":
        assert edge.reason == "unknown_balance"


def test_hero_zero_then_five_hundred_eth():
    seeds = cases("native")
    (inbound,) = read_transfers("hero", seeds["hero"])
    (outbound,) = read_transfers("outgoing", seeds["outgoing"])
    assert inbound.tx_index == 0 and inbound.recipient == outbound.sender
    assert inbound.block < outbound.block
    assert trace_inbound(inbound, offline).opening_wei == 0
    base = balance_url(inbound).split("&blockno=")[0]
    for block in (inbound.block, outbound.block - 1):
        snapshot = offline(f"{base}&blockno={block}")
        assert snapshot["status"] == "1"
        assert int(snapshot["result"]) == 500 * 10**18
    assert int(capture("outgoing_after")["result"]) == outbound.amount_wei
    assert replay_hero().count("Observed transfer") == 2
    assert "mixed_funds" in replay_hero()


def test_gross_transfer_is_not_sum_of_internal_rows():
    seeds = cases("native")
    first, second = read_transfers("ronin", seeds["ronin"])
    assert first.recipient == second.sender
    assert first.amount_wei == second.amount_wei == 173600 * 10**18
    stars = read_transfers("stars", seeds["stars"])
    assert stars[0].amount_wei == 10**18
    assert stars[0].recipient == stars[1].sender
    assert stars[-1].recipient == stars[0].sender
    assert [t.internal_row for t in stars[1:]] == list(range(11))


def test_wrong_euler_seed_and_failed_receipt_are_rejected():
    with pytest.raises(ValueError):
        evm_address("0xb66cd96627448cc26fbb6bca4841ffbe6dbfb995db")
    tx = capture("euler_tx")["result"]
    receipt = capture("euler_receipt")["result"]
    with pytest.raises(ValueError):
        movements(1, tx["hash"], tx, receipt | {"status": "0x0"}, capture("euler"))


def test_independent_swap_requires_exact_bitcoin_output():
    seed = cases("crosschain")["swap"]
    (inbound,) = read_transfers("swap", seed)
    assert inbound.amount_wei == seed["amount_wei"]
    mid, btc = capture("swap"), capture("swap_btc")
    assert MANIFEST["swap"]["source"].endswith(inbound.tx_hash[2:].upper())
    swap = match_swap(inbound, mid, btc)
    assert type(swap).__name__ == seed["kind"]
    assert (swap.address, swap.btc_txid, swap.vout, swap.amount_sat) == (
        seed["address"],
        seed["btc_txid"],
        seed["vout"],
        seed["amount_sat"],
    )
    report = CitationVerifier("swap", [Record("swap", "EV-01", swap)]).render(
        [{"case_id": "swap", "ev_id": "EV-01", "kind": "VerifiedSwap"}]
    )
    assert (
        inbound.tx_hash in report and swap.btc_txid in report and "221535 sat" in report
    )
    assert match_swap(inbound, mid, btc | {"status": {"confirmed": False}}) is None
    assert match_swap(inbound, mid, btc | {"vout": btc["vout"] * 2}) is None
    for field, value in [
        ("value", 221535.0),
        ("value", 221536),
        ("scriptpubkey_address", "other"),
    ]:
        assert (
            match_swap(inbound, mid, btc | {"vout": [btc["vout"][0] | {field: value}]})
            is None
        )
    for change in ({"type": "refund"}, {"status": "pending"}, {"out": []}):
        assert (
            match_swap(inbound, {"actions": [mid["actions"][0] | change]}, btc) is None
        )


def test_thorchain_incident_cannot_supply_a_verified_swap():
    seed = cases("crosschain")["incident"]
    assert seed["outcome"] == "unresolved"
    for suffix, address in zip("ab", seed["eth_addresses"], strict=True):
        assert MANIFEST["incident_eth_" + suffix]["source"].endswith(address)
    assert MANIFEST["incident_btc_address"]["source"].endswith(seed["btc_address"])
    incoming = [
        t
        for t in capture("incident_btc")
        if any(o.get("scriptpubkey_address") == seed["btc_address"] for o in t["vout"])
    ]
    assert len(incoming) == 2
    assert {t["txid"].upper() for t in incoming} == {
        MANIFEST["incident_btc_" + s]["source"].split("=")[-1] for s in "ab"
    }
    (refund,) = capture("incident_eth_a")["actions"]
    assert (refund["type"], refund["status"], refund["out"]) == (
        "refund",
        "pending",
        [],
    )
    for name in (
        "incident_eth_b",
        "incident_btc_address",
        "incident_btc_a",
        "incident_btc_b",
    ):
        assert not capture(name)["actions"]
    (inbound,) = read_transfers("refund", seed)
    assert inbound.sender == seed["eth_addresses"][0]
    assert refund["in"][0]["txID"].lower() == inbound.tx_hash[2:]
    for name in (
        "incident_eth_a",
        "incident_eth_b",
        "incident_btc_address",
        "incident_btc_a",
        "incident_btc_b",
    ):
        for payment in incoming:
            assert match_swap(inbound, capture(name), payment) is None


def test_exchange_label_cannot_prove_a_payment_or_identify_an_untagged_wallet():
    label = Attribution(**cases("attribution"))
    assert label.address in label.source
    verifier = CitationVerifier("control", [Record("control", "EV-01", label)])
    citation = {"case_id": "control", "ev_id": "EV-01", "kind": "Attribution"}
    assert "Binance 14 per https://" in verifier.render([citation])
    unrelated = cases("native")["outgoing"]["recipient"]
    for change in (
        {"kind": "ObservedFact"},
        {"address": unrelated},
        {"kind": "CashOut"},
    ):
        with pytest.raises(ValueError):
            verifier.render([citation | change])


def test_other_activity_or_failed_index_cannot_prove_zero():
    (t,) = read_transfers("outgoing", cases("native")["outgoing"])
    rows = capture("outgoing_normal")
    for response in (
        rows | {"result": rows["result"] * 2},
        {"status": "0", "message": "Rate limit", "result": []},
        {"status": "1", "result": [{"hash": "unrelated"}]},
    ):
        assert (
            trace_inbound(t, lambda url, response=response: response).reason
            == "unknown_balance"
        )
        assert (
            trace_inbound(
                t, lambda url, response=response: rows if "txlist&" in url else response
            ).reason
            == "unknown_balance"
        )
