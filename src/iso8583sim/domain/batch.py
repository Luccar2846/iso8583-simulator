"""Registro del lote y mapeo de una transacción a su par de mensajes 0200/0210."""

from dataclasses import dataclass

from iso8583sim.features.codec import Message
from iso8583sim.features.generation import Transaction

REQUEST_MTI = "0200"
RESPONSE_MTI = "0210"
APPROVED = "00"

@dataclass(frozen=True)
class FraudLabel:
    """Etiqueta de fraude de un registro: si lo es y con qué patrón (``None`` si no lo es)."""

    fraud: bool
    pattern: str | None


@dataclass(frozen=True)
class BatchRecord:
    """Una transacción con su par de mensajes 0200/0210 y los bytes codificados de cada uno."""

    transaction: Transaction
    request: Message
    response: Message
    request_wire: bytes
    response_wire: bytes
    label: FraudLabel | None = None

def transaction_to_messages(tx: Transaction) -> tuple[Message, Message]:
    """Convierte una transacción en ``(petición 0200, respuesta 0210)``; no codifica.

    La hora de transmisión es la local de ``tx.timestamp``; el año no se modela.
    """
    ts = tx.timestamp
    common = {
        2: tx.card.pan,
        3: tx.processing_code,
        4: f"{tx.amount:012d}",
        7: f"{ts.month:02d}{ts.day:02d}{ts.hour:02d}{ts.minute:02d}{ts.second:02d}",
        11: tx.stan,
        12: f"{ts.hour:02d}{ts.minute:02d}{ts.second:02d}",
        13: f"{ts.month:02d}{ts.day:02d}",
        32: tx.acceptor.acquirer_id,
        37: tx.rrn,
        41: tx.acceptor.terminal_id,
        42: tx.acceptor.merchant_id,
        49: tx.currency,
    }
    request_fields = {
        **common,
        18: tx.acceptor.mcc,
        22: tx.pos_entry_mode,
        25: tx.pos_condition_code,
    }
    response_fields = {**common, 39: tx.response_code}
    if tx.response_code == APPROVED and tx.auth_code is not None:
        response_fields[38] = tx.auth_code
    return (
        Message(REQUEST_MTI, dict(sorted(request_fields.items()))),
        Message(RESPONSE_MTI, dict(sorted(response_fields.items()))),
    )
