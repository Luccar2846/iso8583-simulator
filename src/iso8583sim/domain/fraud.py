"""Regla del fraude por monto atípico: qué registros se vuelven fraude y con qué monto."""

import math
import random
from dataclasses import replace

from iso8583sim.domain.batch import BatchRecord, FraudLabel, transaction_to_messages
from iso8583sim.features.generation import (
    Channel,
    InvalidParameterError,
    Transaction,
    max_amount,
    usual_amount,
)

ATYPICAL_AMOUNT = "atypical_amount"
ATYPICAL_MIN_RATIO = 10.0
ATYPICAL_MAX_RATIO = 30.0
MAX_FRAUD_PER_MILLE = 100
NOT_FRAUD = FraudLabel(False, None)


def atypical_threshold(tx: Transaction) -> int:
    """Monto mínimo atípico: ``ATYPICAL_MIN_RATIO`` veces lo habitual de la tarjeta, hacia arriba."""
    return math.ceil(ATYPICAL_MIN_RATIO * usual_amount(tx.card, tx.acceptor.channel))


def choose_frauds(
    records: tuple[BatchRecord, ...], seed: int, per_mille: int
) -> dict[int, int]:
    """Elige ``len(records) * per_mille // 1000`` registros POS o ECOM y su monto atípico.

    Devuelve ``{índice: monto}``. Usa su propio azar, ``random.Random(f"fraud:{seed}")``: un
    solo ``sample`` y luego un sorteo log-uniforme de proporción por registro, en orden de
    índice. Sin elegibles suficientes lanza ``InvalidParameterError``. No valida los tipos.
    """
    rng = random.Random(f"fraud:{seed}")
    wanted = len(records) * per_mille // 1000
    eligible = [
        index
        for index, record in enumerate(records)
        if record.transaction.acceptor.channel is not Channel.ATM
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
