"""Autorización del lote: decisión por reglas de cada 0200 con cuentas sintéticas."""

from dataclasses import replace
from datetime import datetime

from iso8583sim.domain.accounts import build_accounts
from iso8583sim.domain.authorizer import Account, Authorizer
from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.fraud import FraudRates
from iso8583sim.features.generation import InvalidParameterError, build_card_pool
from iso8583sim.usecases.batch import BatchError, generate_batch, round_trip
from iso8583sim.usecases.fraud import inject_fraud


def authorize_batch(
    records: tuple[BatchRecord, ...], accounts: tuple[Account, ...]
) -> tuple[BatchRecord, ...]:
    """Decide cada 0200 del lote, en orden y con estado, y devuelve registros coherentes.

    Cada llamada crea un ``Authorizer`` nuevo. Reemplaza el 0210, sus bytes y
    ``response_code``/``auth_code`` de la transacción; lo demás queda igual. Cada 0210 nuevo pasa
    por ``round_trip``; se procesan todos los registros y, si alguno falla, se lanza ``BatchError``
    (paso ``autorización``). Los errores del autorizador salen en el momento.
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
    failed = 0
    first_index = -1
    for index, record in enumerate(records):
        response = authorizer.authorize(record.request)
        transaction = replace(
            record.transaction,
            response_code=response.fields[39],
            auth_code=response.fields.get(38),
        )
        response_ok, response_wire = round_trip(response)
        if not response_ok:
            if failed == 0:
                first_index = index
            failed += 1
        result.append(
            replace(
                record,
                transaction=transaction,
                response=response,
                response_wire=response_wire,
            )
        )
    if failed:
        raise BatchError(failed, len(result), first_index, "autorización")
    return tuple(result)


def generate_authorized_batch(
    seed: int,
    count: int,
    start: datetime,
    days: int = 7,
    fraud: FraudRates | None = None,
) -> tuple[BatchRecord, ...]:
    """Genera el lote de ``seed`` y lo autoriza con las cuentas de su mismo pool.

    El pool es ``build_card_pool(seed)``, el mismo que usa ``generate_batch``, y las cuentas
    son ``build_accounts(pool, seed, count)``. Los argumentos inválidos lanzan la misma
    excepción que ``generate_batch``; ``BatchError`` se propaga sin cambios. Si
    ``fraud`` no es ``None``, el fraude se inyecta (``inject_fraud``) antes de autorizar.
    """
    pool = build_card_pool(seed)
    records = generate_batch(seed, count, start, days, pool=pool)
    if fraud is not None:
        records = inject_fraud(records, seed, fraud)
    return authorize_batch(records, build_accounts(pool, seed, count))
