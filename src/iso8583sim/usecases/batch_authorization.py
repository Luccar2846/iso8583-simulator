"""Autorización del lote: decisión por reglas de cada 0200 con cuentas sintéticas."""

from dataclasses import replace

from iso8583sim.domain.authorizer import Account, Authorizer
from iso8583sim.domain.batch import BatchRecord
from iso8583sim.features.codec import encode
from iso8583sim.features.generation import InvalidParameterError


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
