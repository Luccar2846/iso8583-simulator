"""Reglas del fraude etiquetado: monto atípico y ráfaga; qué registros se vuelven fraude y cómo."""

import math
import random
from dataclasses import dataclass, replace
from datetime import timedelta

from iso8583sim.domain.batch import BatchRecord, FraudLabel, transaction_to_messages
from iso8583sim.features.generation import (
    CURRENCY_BY_COUNTRY,
    Card,
    Channel,
    InvalidParameterError,
    Transaction,
    draw_amount,
    max_amount,
    usual_amount,
)

ATYPICAL_AMOUNT = "atypical_amount"
ATYPICAL_MIN_RATIO = 10.0
ATYPICAL_MAX_RATIO = 30.0
BURST = "burst"
BURST_WINDOW = timedelta(minutes=10)
BURST_MIN_SIZE = 3
BURST_MAX_SIZE = 5
MAX_FRAUD_PER_MILLE = 100
NOT_FRAUD = FraudLabel(False, None)


@dataclass(frozen=True)
class FraudRates:
    """Tasas de fraude por mil, una por patrón: monto atípico y ráfaga. No valida."""

    atypical: int = 0
    burst: int = 0


def atypical_threshold(tx: Transaction) -> int:
    """Monto mínimo atípico: ``ATYPICAL_MIN_RATIO`` veces lo habitual de la tarjeta, hacia arriba."""
    return math.ceil(ATYPICAL_MIN_RATIO * usual_amount(tx.card, tx.acceptor.channel))


def choose_frauds(
    records: tuple[BatchRecord, ...],
    seed: int,
    per_mille: int,
    taken: frozenset[int] = frozenset(),
) -> dict[int, int]:
    """Elige ``len(records) * per_mille // 1000`` registros POS o ECOM y su monto atípico.

    Devuelve ``{índice: monto}``. Usa su propio azar, ``random.Random(f"fraud:{seed}")``: un
    solo ``sample`` y luego un sorteo log-uniforme de proporción por registro, en orden de
    índice. Los índices de ``taken`` no son elegibles. Sin elegibles suficientes lanza
    ``InvalidParameterError``. No valida los tipos.
    """
    rng = random.Random(f"fraud:{seed}")
    wanted = len(records) * per_mille // 1000
    eligible = [
        index
        for index, record in enumerate(records)
        if record.transaction.acceptor.channel is not Channel.ATM and index not in taken
    ]
    if wanted > len(eligible):
        raise InvalidParameterError(
            f"no hay registros POS o ECOM para {wanted} fraudes (hay {len(eligible)})",
            parameter="fraud_per_mille",
        )
    chosen = sorted(rng.sample(eligible, wanted))
    low, high = math.log(ATYPICAL_MIN_RATIO), math.log(ATYPICAL_MAX_RATIO)
    result: dict[int, int] = {}
    for index in chosen:
        ratio = math.exp(rng.uniform(low, high))
        tx = records[index].transaction
        amount = round(ratio * usual_amount(tx.card, tx.acceptor.channel))
        result[index] = min(max(amount, atypical_threshold(tx)), max_amount(tx.currency))
    return result


def atypical_record(record: BatchRecord, amount: int) -> BatchRecord:
    """Registro con ``amount`` en la transacción, mensajes rehechos y etiqueta de fraude.

    No toca los bytes (``request_wire`` y ``response_wire`` quedan como estaban).
    """
    transaction = replace(record.transaction, amount=amount)
    request, response = transaction_to_messages(transaction)
    return replace(
        record,
        transaction=transaction,
        request=request,
        response=response,
        label=FraudLabel(True, ATYPICAL_AMOUNT),
    )


def _burst_followers(
    records: tuple[BatchRecord, ...], first: int, in_burst: dict[int, tuple[Card, int]]
) -> list[int]:
    """Índices que pueden seguir a la compra ``first``, en orden creciente.

    Son los POS o ECOM posteriores que no están en ``in_burst`` y cuya hora no pasa de la de
    ``first`` más ``BURST_WINDOW``. Como ``records`` está ordenado por hora, se detiene en cuanto
    se acaba la ventana en lugar de recorrer todo el lote.
    """
    limit = records[first].transaction.timestamp + BURST_WINDOW
    followers = []
    for index in range(first + 1, len(records)):
        transaction = records[index].transaction
        if transaction.timestamp > limit:
            break
        if transaction.acceptor.channel is not Channel.ATM and index not in in_burst:
            followers.append(index)
    return followers


def choose_bursts(
    records: tuple[BatchRecord, ...], seed: int, per_mille: int
) -> dict[int, tuple[Card, int]]:
    """Arma ráfagas de ``BURST_MIN_SIZE`` a ``BURST_MAX_SIZE`` compras con la misma tarjeta.

    Elige ``len(records) * per_mille // 1000`` registros POS o ECOM y devuelve
    ``{índice: (tarjeta, monto)}``. Cada ráfaga parte de una primera compra (que conserva
    tarjeta y monto) y de otras posteriores, a ``BURST_WINDOW`` o menos de la primera, que pasan a
    su tarjeta con un monto habitual en ella. Usa su propio azar, ``random.Random(f"burst:{seed}")``.
    Supone ``records`` ordenado por hora y no valida los tipos. Lanza ``InvalidParameterError`` si
    la cantidad es positiva pero menor que ``BURST_MIN_SIZE`` o si no se logra armar la cantidad pedida.
    """
    rng = random.Random(f"burst:{seed}")
    wanted = len(records) * per_mille // 1000
    if 0 < wanted < BURST_MIN_SIZE:
        raise InvalidParameterError(
            f"una ráfaga necesita al menos {BURST_MIN_SIZE} transacciones y la tasa da {wanted}",
            parameter="burst_per_mille",
        )
    eligible = [
        index
        for index, record in enumerate(records)
        if record.transaction.acceptor.channel is not Channel.ATM
    ]
    result: dict[int, tuple[Card, int]] = {}
    for first in rng.sample(eligible, len(eligible)):
        rest = wanted - len(result)
        if rest == 0:
            break
        if first in result:
            continue
        followers = _burst_followers(records, first, result)
        sizes = [
            size
            for size in range(BURST_MIN_SIZE, BURST_MAX_SIZE + 1)
            if size - 1 <= len(followers) and (rest - size == 0 or rest - size >= BURST_MIN_SIZE)
        ]
        if not sizes:
            continue
        size = rng.choice(sizes)
        members = sorted(rng.sample(followers, size - 1))
        card = records[first].transaction.card
        result[first] = (card, records[first].transaction.amount)
        for index in members:
            channel = records[index].transaction.acceptor.channel
            result[index] = (card, draw_amount(rng, card, channel))
    if len(result) < wanted:
        raise InvalidParameterError(
            f"no hay compras bastante juntas para {wanted} fraudes en ráfaga "
            f"(se armaron {len(result)})",
            parameter="burst_per_mille",
        )
    return result


def burst_record(record: BatchRecord, card: Card, amount: int) -> BatchRecord:
    """Registro con ``card``, su moneda y ``amount``, mensajes rehechos y etiqueta de ráfaga.

    No toca los bytes (``request_wire`` y ``response_wire`` quedan como estaban).
    """
    transaction = replace(
        record.transaction,
        card=card,
        currency=CURRENCY_BY_COUNTRY[card.issuer.country],
        amount=amount,
    )
    request, response = transaction_to_messages(transaction)
    return replace(
        record,
        transaction=transaction,
        request=request,
        response=response,
        label=FraudLabel(True, BURST),
    )
