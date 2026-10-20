"""Catálogo fijo de aceptadores sintéticos (comercio, terminal, adquirente y MCC)."""

from dataclasses import dataclass
from enum import Enum


class Channel(Enum):
    """Canal de captura de la transacción."""

    POS = "pos"
    ATM = "atm"
    ECOM = "ecom"


@dataclass(frozen=True)
class Acceptor:
    """Aceptador: canal, comercio (DE 42), terminal (DE 41), adquirente (DE 32) y MCC."""

    channel: Channel
    merchant_id: str
    terminal_id: str
    acquirer_id: str
    mcc: str


ACQUIRERS = ("40000000001", "40000000002", "40000000003")
POS_MCCS = ("5411", "5812", "5541", "5311", "5912", "5999")
ATM_MCC = "6011"
ECOM_MCCS = ("5964", "5732", "4899", "5818")


def _build_acceptors() -> tuple[Acceptor, ...]:
    pos = [
        Acceptor(
            Channel.POS,
            f"MER{m:012d}",
            f"T{2 * (m - 1) + j:07d}",
            ACQUIRERS[(m - 1) % 3],
            POS_MCCS[(m - 1) // 4],
        )
        for m in range(1, 25)
        for j in (1, 2)
    ]
    atm = [
        Acceptor(Channel.ATM, f"ATM{a:012d}", f"A{a:07d}", ACQUIRERS[(a - 1) % 3], ATM_MCC)
        for a in range(1, 7)
    ]
    ecom = [
        Acceptor(
            Channel.ECOM, f"WEB{e:012d}", f"W{e:07d}", ACQUIRERS[(e - 1) % 3], ECOM_MCCS[e - 1]
        )
        for e in range(1, 5)
    ]
    return tuple(pos + atm + ecom)


ACCEPTORS: tuple[Acceptor, ...] = _build_acceptors()
