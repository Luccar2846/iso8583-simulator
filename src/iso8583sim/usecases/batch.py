"""Lote reproducible de mensajes ISO 8583: compone el generador de transacciones con el códec."""

from datetime import datetime

from iso8583sim.domain.batch import BatchRecord, transaction_to_messages
from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import (
    Card,
    InvalidParameterError,
    build_card_pool,
    generate_transactions,
)
from iso8583sim.shared import Iso8583SimError


class BatchError(Iso8583SimError):
    """Algún mensaje del lote no hizo la ida y vuelta por el códec.

    ``stage`` es el paso que falló: ``generación``, ``fraude``, ``autorización`` o ``reversos``.
    ``failed`` cuenta registros (en ``reversos``, reversos), ``total`` los registros comprobados y
    ``first_index`` el índice del primero que falló; en ``reversos``, ``total`` y ``first_index``
    cuentan reversos, no transacciones del lote. Sin ``stage`` el mensaje no nombra el paso.
    """

    def __init__(self, failed: int, total: int, first_index: int, stage: str | None = None) -> None:
        message = (
            f"{failed} de {total} registros no hicieron la ida y vuelta "
            f"(el primero, el índice {first_index})"
        )
        if stage is not None:
            message += f"; paso: {stage}"
        super().__init__(message)
        self.failed = failed
        self.total = total
        self.first_index = first_index
        self.stage = stage



def round_trip(message: Message) -> tuple[bool, bytes]:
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
        request_ok, request_wire = round_trip(request)
        response_ok, response_wire = round_trip(response)
        if not (request_ok and response_ok):
            if failed == 0:
                first_index = index
            failed += 1
        records.append(BatchRecord(tx, request, response, request_wire, response_wire))
    if failed:
        raise BatchError(failed, len(records), first_index, "generación")
    return tuple(records)
