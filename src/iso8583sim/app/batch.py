"""Lote de mensajes ISO 8583: compone el generador de transacciones con el códec.

Cada transacción sintética produce un par 0200/0210, se codifica, se decodifica y se compara
con el original (ida y vuelta). La composición vive aquí porque ``generation`` y ``codec`` no
se importan entre sí.
"""

from dataclasses import dataclass
from datetime import datetime

from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import (
    Card,
    InvalidParameterError,
    Transaction,
    build_card_pool,
    generate_transactions,
)


class BatchError(Exception):
    """Fallo de ida y vuelta en uno o más registros del lote."""

    def __init__(self, failed: int, total: int, first_index: int) -> None:
        super().__init__(
            f"{failed} de {total} registros no hicieron la ida y vuelta "
            f"(primero: índice {first_index})"
        )
        self.failed = failed
        self.total = total
        self.first_index = first_index


@dataclass(frozen=True)
class BatchRecord:
    """Transacción con su petición, su respuesta y los bytes de ambas."""

    transaction: Transaction
    request: Message
    response: Message
    request_wire: bytes
    response_wire: bytes


def transaction_to_messages(tx: Transaction) -> tuple[Message, Message]:
    """Convierte una transacción en ``(petición 0200, respuesta 0210)``; no codifica."""
    ts = tx.timestamp
    common = {
        2: tx.card.pan,
        3: tx.processing_code,
        4: f"{tx.amount:012d}",
        7: ts.strftime("%m%d%H%M%S"),
        11: tx.stan,
        12: ts.strftime("%H%M%S"),
        13: ts.strftime("%m%d"),
        32: tx.acceptor.acquirer_id,
        37: tx.rrn,
        41: tx.acceptor.terminal_id,
        42: tx.acceptor.merchant_id,
        49: tx.currency,
    }
    request = Message(
        "0200",
        {
            **common,
            18: tx.acceptor.mcc,
            22: tx.pos_entry_mode,
            25: tx.pos_condition_code,
        },
    )
    response_fields = {**common, 39: tx.response_code}
    if tx.response_code == "00":
        response_fields[38] = tx.auth_code
    return request, Message("0210", response_fields)


def _round_trip(message: Message) -> tuple[bytes, bool]:
    """Codifica y decodifica; devuelve los bytes y si la ida y vuelta coincide."""
    try:
        wire = encode(message)
        return wire, decode(wire) == message
    except CodecError:
        return b"", False


def generate_batch(
    seed: int,
    count: int,
    start: datetime,
    days: int = 7,
    pool: tuple[Card, ...] | None = None,
) -> tuple[BatchRecord, ...]:
    """Genera ``count`` transacciones y sus mensajes 0200/0210, con ida y vuelta comprobada.

    Determinista según ``seed``. Si algún registro falla la ida y vuelta, lanza ``BatchError``.
    """
    if type(seed) is not int:
        raise InvalidParameterError("seed debe ser un int", parameter="seed")
    if pool is None:
        pool = build_card_pool(seed)
    transactions = generate_transactions(pool, seed, count, start, days)

    records = []
    failed = 0
    first_index = -1
    for index, tx in enumerate(transactions):
        request, response = transaction_to_messages(tx)
        request_wire, request_ok = _round_trip(request)
        response_wire, response_ok = _round_trip(response)
        if not (request_ok and response_ok):
            if failed == 0:
                first_index = index
            failed += 1
        records.append(BatchRecord(tx, request, response, request_wire, response_wire))
    if failed:
        raise BatchError(failed, len(transactions), first_index)
    return tuple(records)
