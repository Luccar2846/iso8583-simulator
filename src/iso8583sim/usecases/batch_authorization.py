"""Autorización del lote: cuentas sintéticas desde el pool y decisión por reglas de cada 0200."""

import math
import random
from dataclasses import replace

from iso8583sim.features.codec import encode
from iso8583sim.features.generation import (
    AMOUNT_SCALE,
    CURRENCY_BY_COUNTRY,
    MAX_BATCH_SIZE,
    Card,
    InvalidParameterError,
)
from iso8583sim.usecases.authorizer import Account, Authorizer
from iso8583sim.usecases.batch import BatchRecord

ACCOUNT_STATUS_WEIGHTS = (("active", 970), ("blocked", 15), ("lost", 10), ("stolen", 5))
ECOM_ENABLED_PER_MIL = 900
ATM_DAILY_LIMITS = {"debit": 50_000, "credit": 30_000}
MIN_AVAILABLE = 50_000
EXPECTED_TICKET = 6_000
HEADROOM_MEDIAN = 2.5
HEADROOM_SIGMA = 0.5

_STATUSES = tuple(status for status, _ in ACCOUNT_STATUS_WEIGHTS)
_CUM_WEIGHTS = tuple(
    sum(weight for _, weight in ACCOUNT_STATUS_WEIGHTS[: i + 1])
    for i in range(len(ACCOUNT_STATUS_WEIGHTS))
)


def build_accounts(pool: tuple[Card, ...], seed: int, count: int) -> tuple[Account, ...]:
    """Crea una cuenta sintética por tarjeta del pool, determinista según ``seed``.

    El disponible se calibra al gasto esperado de la tarjeta en un lote de ``count``
    transacciones. Lanza ``InvalidParameterError`` si ``pool``, ``seed`` o ``count`` no son válidos.
    """
    if type(pool) is not tuple or not pool or any(type(card) is not Card for card in pool):
        raise InvalidParameterError(
            "pool debe ser una tupla no vacía de Card", parameter="pool"
        )
    if type(seed) is not int:
        raise InvalidParameterError("seed debe ser un int", parameter="seed")
    if type(count) is not int or not 1 <= count <= MAX_BATCH_SIZE:
        raise InvalidParameterError(
            f"count debe ser un int entre 1 y {MAX_BATCH_SIZE}", parameter="count"
        )
    rng = random.Random(f"accounts:{seed}")
    total = sum(card.activity for card in pool)
    accounts = []
    for card in pool:
        currency = CURRENCY_BY_COUNTRY[card.issuer.country]
        scale = AMOUNT_SCALE[currency]
        status = rng.choices(_STATUSES, cum_weights=_CUM_WEIGHTS)[0]
        ecom_enabled = rng.randrange(1000) < ECOM_ENABLED_PER_MIL
        headroom = rng.lognormvariate(math.log(HEADROOM_MEDIAN), HEADROOM_SIGMA)
        expected = card.activity / total * count * EXPECTED_TICKET * scale
        available = round(max(MIN_AVAILABLE * scale, expected) * headroom)
        accounts.append(
            Account(
                pan=card.pan,
                status=status,
                currency=currency,
                available=available,
                ecom_enabled=ecom_enabled,
                atm_daily_limit=ATM_DAILY_LIMITS[card.issuer.product] * scale,
            )
        )
    return tuple(accounts)


def authorize_batch(
    records: tuple[BatchRecord, ...], accounts: tuple[Account, ...]
) -> tuple[BatchRecord, ...]:
    """Decide cada 0200 del lote, en orden y con estado, y devuelve registros coherentes.

    Cada llamada crea un ``Authorizer`` nuevo. Reemplaza el 0210, sus bytes y
    ``response_code``/``auth_code`` de la transacción; lo demás queda igual.
    """
    if (
        type(records) is not tuple
        or not records
        or any(type(record) is not BatchRecord for record in records)
    ):
        raise InvalidParameterError(
            "records debe ser una tupla no vacía de BatchRecord", parameter="records"
        )
    authorizer = Authorizer(accounts)
    result = []
    for record in records:
        response = authorizer.authorize(record.request)
        transaction = replace(
            record.transaction,
            response_code=response.fields[39],
            auth_code=response.fields.get(38),
        )
        result.append(
            BatchRecord(
                transaction=transaction,
                request=record.request,
                response=response,
                request_wire=record.request_wire,
                response_wire=encode(response),
            )
        )
    return tuple(result)
