"""Pruebas del catálogo de aceptadores."""

import dataclasses
import string
from collections import Counter

import pytest

from iso8583sim.features.generation import (
    ACCEPTORS,
    ACQUIRERS,
    ATM_MCC,
    ECOM_MCCS,
    POS_MCCS,
    Acceptor,
    Channel,
)


def _by_channel(channel):
    return [a for a in ACCEPTORS if a.channel is channel]


def test_size_and_channel_split():
    assert len(ACCEPTORS) == 58
    assert len(_by_channel(Channel.POS)) == 48
    assert len(_by_channel(Channel.ATM)) == 6
    assert len(_by_channel(Channel.ECOM)) == 4
    assert [a.channel for a in ACCEPTORS] == (
        [Channel.POS] * 48 + [Channel.ATM] * 6 + [Channel.ECOM] * 4
    )


def test_constants_match_spec():
    assert ACQUIRERS == ("40000000001", "40000000002", "40000000003")
    assert POS_MCCS == ("5411", "5812", "5541", "5311", "5912", "5999")
    assert ATM_MCC == "6011"
    assert ECOM_MCCS == ("5964", "5732", "4899", "5818")
    assert [c.value for c in Channel] == ["pos", "atm", "ecom"]


def test_fields_fit_codec_profile():
    for a in ACCEPTORS:
        assert len(a.merchant_id) == 15
        assert len(a.terminal_id) == 8
        assert len(a.acquirer_id) == 11
        assert len(a.mcc) == 4
        assert a.acquirer_id.isascii() and a.acquirer_id.isdigit()
        assert a.mcc.isascii() and a.mcc.isdigit()
        for text in (a.merchant_id, a.terminal_id, a.acquirer_id, a.mcc):
            assert all(ch in string.printable and ch not in string.whitespace for ch in text)


def test_terminals_unique_and_merchant_count():
    assert len({a.terminal_id for a in ACCEPTORS}) == 58
    assert len({a.merchant_id for a in ACCEPTORS}) == 34


def test_pos_structure():
    pos = _by_channel(Channel.POS)
    per_merchant = Counter(a.merchant_id for a in pos)
    assert len(per_merchant) == 24
    assert set(per_merchant.values()) == {2}
    per_mcc = Counter(a.mcc for a in pos)
    assert set(per_mcc) == set(POS_MCCS)
    assert set(per_mcc.values()) == {8}


def test_atm_and_ecom_mcc():
    assert {a.mcc for a in _by_channel(Channel.ATM)} == {"6011"}
    assert [a.mcc for a in _by_channel(Channel.ECOM)] == ["5964", "5732", "4899", "5818"]


@pytest.mark.parametrize("channel", list(Channel))
def test_every_acquirer_in_every_channel(channel):
    assert {a.acquirer_id for a in _by_channel(channel)} == set(ACQUIRERS)


def test_acceptor_is_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        ACCEPTORS[0].mcc = "0000"  # type: ignore[misc]


def test_catalog_equals_table_formulas():
    acquirers = ["40000000001", "40000000002", "40000000003"]
    pos_mccs = ["5411", "5812", "5541", "5311", "5912", "5999"]
    ecom_mccs = ["5964", "5732", "4899", "5818"]
    expected = []
    for m in range(1, 25):
        for j in (1, 2):
            expected.append(
                Acceptor(
                    Channel.POS,
                    "MER" + str(m).zfill(12),
                    "T" + str(2 * (m - 1) + j).zfill(7),
                    acquirers[(m - 1) % 3],
                    pos_mccs[(m - 1) // 4],
                )
            )
    for a in range(1, 7):
        expected.append(
            Acceptor(
                Channel.ATM,
                "ATM" + str(a).zfill(12),
                "A" + str(a).zfill(7),
                acquirers[(a - 1) % 3],
                "6011",
            )
        )
    for e in range(1, 5):
        expected.append(
            Acceptor(
                Channel.ECOM,
                "WEB" + str(e).zfill(12),
                "W" + str(e).zfill(7),
                acquirers[(e - 1) % 3],
                ecom_mccs[e - 1],
            )
        )
    assert ACCEPTORS == tuple(expected)
