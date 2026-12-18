from dataclasses import replace
from unittest.mock import Mock

import pytest

from backend.forensics.evidence import (
    Attribution,
    Hypothesis,
    ObservedFact,
    Transfer,
    classify,
)
from backend.forensics.routescan import trace_inbound
from backend.harness.verifier import CitationVerifier, Record

ETH = 10**18
INCOMING = Transfer(
    1, "0x" + "a" * 64, 101, 0, "0x" + "1" * 40, "0x" + "2" * 40, 10 * ETH
)


@pytest.mark.parametrize("bad", [True, -1, 0.1, "100", 10.0])
def test_integer_only(bad):
    with pytest.raises(ValueError):
        replace(INCOMING, amount_wei=bad)
    with pytest.raises(ValueError):
        classify(INCOMING, bad)


def test_opening_balance_separates_movement_from_inference():
    get = Mock(return_value={"status": "1", "result": "0"})
    assert trace_inbound(INCOMING, get) == ObservedFact(INCOMING)
    get.assert_called_once_with(
        "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"
        f"?module=account&action=balancehistory&address={INCOMING.recipient}&blockno=100"
    )
    get.return_value["result"] = str(90 * ETH)
    result = trace_inbound(INCOMING, get)
    assert isinstance(result, Hypothesis)
    assert result.reason == "mixed_funds"
    assert result.opening_wei == 90 * ETH
    assert result.transfer.amount_wei == 10 * ETH
    assert classify(INCOMING, 1).reason == "mixed_funds"


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "0", "result": "0"},
        {"status": "1", "result": 0.0},
        {"status": "1", "result": "-1"},
        None,
        {},
        [],
        TimeoutError(),
    ],
)
def test_unknown_is_never_zero(payload):
    get = Mock(side_effect=[payload])
    assert trace_inbound(INCOMING, get).reason == "unknown_balance"


@pytest.mark.parametrize(
    "change",
    [
        {"internal_row": 0},
        {"block": 0},
        {"sender": INCOMING.recipient},
    ],
)
def test_previous_block_is_insufficient(change):
    get = Mock()
    assert trace_inbound(replace(INCOMING, **change), get).reason == "unknown_balance"
    get.assert_not_called()


def test_case_scoped_typed_rendering():
    fact = ObservedFact(INCOMING)
    label = Attribution(1, INCOMING.recipient, "Example", "Test source", "2026-12-18")
    guess = Hypothesis(INCOMING, 90 * ETH, 90)
    records = [
        Record("A", f"EV-0{i}", e) for i, e in enumerate([fact, label, guess], 1)
    ]
    verifier = CitationVerifier("A", records)
    claims = [
        {"case_id": "A", "ev_id": r.ev_id, "kind": type(r.evidence).__name__}
        for r in records
    ]
    text = verifier.render(claims)
    assert f"{INCOMING.sender} → {INCOMING.recipient}, {10 * ETH} wei" in text
    assert "Example per Test source as of 2026-12-18" in text
    assert (
        "mixed_funds, opening balance 90000000000000000000 wei, score 90/100" in text
        and "%" not in text
    )
    for extra in (
        {"ev_id": "EV-99"},
        {"case_id": "B"},
        {"kind": "Bridge"},
        {"kind": "Attribution"},
        {"amount_wei": 50},
        {"tx_hash": "0xfake"},
        {"sender": INCOMING.recipient, "recipient": INCOMING.sender},
        {"text": "The recipient is Binance [EV-01]"},
    ):
        with pytest.raises(ValueError):
            verifier.render([claims[0] | extra])
    for invalid in ([], [claims[2] | {"kind": "ObservedFact"}], ["[EV-01]"]):
        with pytest.raises(ValueError):
            verifier.render(invalid)
    with pytest.raises(ValueError):
        CitationVerifier("A", records * 2)
    with pytest.raises(ValueError):
        CitationVerifier("B", records)


@pytest.mark.parametrize("score", [-1, 101, 0.9, True])
def test_score_boundaries(score):
    with pytest.raises(ValueError):
        Hypothesis(INCOMING, 1, score)
