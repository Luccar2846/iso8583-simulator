"""Reversos 0400/0410 vinculados a un lote: cancelaciones (void), timeouts y reintentos 0401/0411."""

from datetime import datetime

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.reversals import (
    MAX_PER_MILLE,
    RETRY_CAUSE,
    RETRY_REQUEST_MTI,
    RETRY_RESPONSE_MTI,
    REVERSAL_REQUEST_MTI,
    REVERSAL_RESPONSE_MTI,
    ReversalRecord,
    attempt_moment,
    choose_reversals,
    reversal_fields,
    reversal_pair,
    reversal_stan,
)
from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.usecases.batch import BatchError


def _validate(
    records: object,
    seed: object,
    per_mille: object,
    timeout_per_mille: object,
    retry_per_mille: object,
) -> None:
    """Valida los parámetros en orden; el primero inválido gana."""
    if (
        type(records) is not tuple
        or not records
        or any(type(record) is not BatchRecord for record in records)
    ):
        raise InvalidParameterError(
            "records debe ser una tupla no vacía de BatchRecord", parameter="records"
        )
    if type(seed) is not int:
        raise InvalidParameterError("seed debe ser un int", parameter="seed")
    if type(per_mille) is not int or not 0 <= per_mille <= MAX_PER_MILLE:
        raise InvalidParameterError(
            f"per_mille debe ser un int entre 0 y {MAX_PER_MILLE}", parameter="per_mille"
        )
    if type(timeout_per_mille) is not int or not 0 <= timeout_per_mille <= MAX_PER_MILLE:
        raise InvalidParameterError(
            f"timeout_per_mille debe ser un int entre 0 y {MAX_PER_MILLE}",
            parameter="timeout_per_mille",
        )
    if type(retry_per_mille) is not int or not 0 <= retry_per_mille <= MAX_PER_MILLE:
        raise InvalidParameterError(
            f"retry_per_mille debe ser un int entre 0 y {MAX_PER_MILLE}",
            parameter="retry_per_mille",
        )



def _round_trip(message: Message) -> tuple[bool, bytes]:
    """Codifica y decodifica; devuelve si el resultado es igual al original y los bytes."""
    try:
        wire = encode(message)
        return decode(wire) == message, wire
    except CodecError:
        return False, b""



def _checked(message: Message | None, failures: list[bool]) -> bytes | None:
    """Codifica y comprueba la ida y vuelta; anota si falló. Sin mensaje no hay bytes ni fallo."""
    if message is None:
        return None
    ok, wire = _round_trip(message)
    if not ok:
        failures[0] = True
    return wire


def generate_reversals(
    records: tuple[BatchRecord, ...],
    seed: int,
    per_mille: int,
    timeout_per_mille: int = 0,
    retry_per_mille: int = 0,
) -> tuple[ReversalRecord, ...]:
    """Genera reversos 0400/0410 por cancelación (``void``) y por timeout (``timeout``).

    Cancelaciones: ``aprobadas * per_mille // 1000``, entre las aprobadas. Timeouts:
    ``candidatas * timeout_per_mille // 1000``, entre los registros no elegidos como cancelación
    (aprobados o declinados); nadie se reversa dos veces. De los timeouts, ``timeouts *
    retry_per_mille // 1000`` cadenas no reciben respuesta al 0400 y se repiten de 1 a 3 veces
    como 0401 (causa ``retry``, 30 s entre intentos, mismo STAN y DE 90); solo el último 0401
    tiene su 0411 y el 0400 queda sin respuesta. Todo sale de ``random.Random(seed)`` y se devuelve
    por ``original_index`` ascendente (cada 0400 seguido de sus 0401). Se procesan todos los
    registros; si alguno no hace la ida y vuelta por el códec se lanza ``BatchError``
    (``first_index`` es la posición en la salida completa, sin resultado parcial). Si a una
    petición elegida le falta un DE que se copia, se propaga ``KeyError``.
    """
    _validate(records, seed, per_mille, timeout_per_mille, retry_per_mille)
    chosen, retries = choose_reversals(records, seed, per_mille, timeout_per_mille, retry_per_mille)

    total = len(records)
    result: list[ReversalRecord] = []
    failed = 0
    first_index = -1

    def add(
        original_index: int,
        moment: datetime,
        cause: str,
        request: Message,
        response: Message | None,
    ) -> None:
        nonlocal failed, first_index
        failures = [False]
        request_wire = _checked(request, failures)
        response_wire = _checked(response, failures)
        if failures[0]:
            if failed == 0:
                first_index = len(result)
            failed += 1
        result.append(
            ReversalRecord(
                original_index, moment, cause, request, response, request_wire or b"", response_wire
            )
        )

    for position, original_index in enumerate(sorted(chosen)):
        record = records[original_index]
        cause = chosen[original_index]
        original_time = record.transaction.timestamp
        moment = attempt_moment(original_time, cause, 0)
        stan = reversal_stan(total, position)
        attempts = retries.get(original_index, 0)
        fields = reversal_fields(record, moment, stan)
        request, response = reversal_pair(
            fields, REVERSAL_REQUEST_MTI, REVERSAL_RESPONSE_MTI, attempts == 0
        )
        add(original_index, moment, cause, request, response)
        for number in range(1, attempts + 1):
            retry_moment = attempt_moment(original_time, cause, number)
            retry_fields = reversal_fields(record, retry_moment, stan)
            request, response = reversal_pair(
                retry_fields, RETRY_REQUEST_MTI, RETRY_RESPONSE_MTI, number == attempts
            )
            add(original_index, retry_moment, RETRY_CAUSE, request, response)
    if failed:
        raise BatchError(failed, len(result), first_index)
    return tuple(result)
