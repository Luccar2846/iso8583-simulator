"""Lote reproducible de mensajes ISO 8583: compone el generador de transacciones con el códec."""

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
from iso8583sim.shared import Iso8583SimError

REQUEST_MTI = "0200"
RESPONSE_MTI = "0210"
APPROVED = "00"


@dataclass(frozen=True)
class BatchRecord:
    """Una transacción con su par de mensajes 0200/0210 y los bytes codificados de cada uno."""

    transaction: Transaction
    request: Message
    response: Message
    request_wire: bytes
    response_wire: bytes


class BatchError(Iso8583SimError):
    """Algún registro del lote no hizo la ida y vuelta por el códec."""

    def __init__(self, failed: int, total: int, first_index: int) -> None:
        super().__init__(
            f"{failed} de {total} registros no hicieron la ida y vuelta "
            f"(el primero, el índice {first_index})"
        )
        self.failed = failed
        self.total = total
        self.first_index = first_index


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


def _round_trip(message: Message) -> tuple[bool, bytes]:
    """Codifica y decodifica; devuelve si el resultado es igual al original y los bytes."""
    try:
        wire = encode(message)
        return decode(wire) == message, wire
    except CodecError:
        return False, b""


def generate_batch(
    seed: int,
    count: int,
    start: datetime,
    days: int = 7,
    pool: tuple[Card, ...] | None = None,
) -> tuple[BatchRecord, ...]:
    """Genera ``count`` transacciones y su par 0200/0210 codificado, deterministas según ``seed``.

    Sin ``pool`` se construye con ``build_card_pool(seed)``. Los demás parámetros los valida
    ``generate_transactions``. Se procesan todos los registros; si alguno no hace la ida y
    vuelta por el códec se lanza ``BatchError``: no hay lote parcial.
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
        request_ok, request_wire = _round_trip(request)
        response_ok, response_wire = _round_trip(response)
        if not (request_ok and response_ok):
            if failed == 0:
                first_index = index
            failed += 1
        records.append(BatchRecord(tx, request, response, request_wire, response_wire))
    if failed:
        raise BatchError(failed, len(records), first_index)
    return tuple(records)
