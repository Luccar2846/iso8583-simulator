"""Reversos 0400/0410 vinculados a un lote: cancelaciones (void), timeouts y reintentos 0401/0411."""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from iso8583sim.usecases.batch import APPROVED, BatchError, BatchRecord
from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import InvalidParameterError

REVERSAL_REQUEST_MTI = "0400"
REVERSAL_RESPONSE_MTI = "0410"
RETRY_REQUEST_MTI = "0401"
RETRY_RESPONSE_MTI = "0411"
VOID_CAUSE = "void"
TIMEOUT_CAUSE = "timeout"
RETRY_CAUSE = "retry"
MAX_RETRIES = 3
VOID_DELAY = timedelta(seconds=60)
TIMEOUT_DELAY = timedelta(seconds=30)
RETRY_DELAY = timedelta(seconds=30)
_DELAYS = {VOID_CAUSE: VOID_DELAY, TIMEOUT_CAUSE: TIMEOUT_DELAY}
REVERSAL_RESPONSE_CODE = "00"
MAX_PER_MILLE = 1000
_COPIED_FIELDS = (2, 3, 4, 32, 37, 41, 42, 49)
_FORWARDING_INSTITUTION = "00000000000"


@dataclass(frozen=True)
class ReversalRecord:
    """Un reverso (0400/0410 o 0401/0411) con la posición de su original y los bytes codificados.

    ``response`` y ``response_wire`` son ``None`` cuando el intento no recibió respuesta.
    """

    original_index: int
    timestamp: datetime
    cause: str
    request: Message
    response: Message | None
    request_wire: bytes
    response_wire: bytes | None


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


def _link_field(original: Message) -> str:
    """Arma el DE 90 (42 dígitos) a partir de la petición original."""
    fields = original.fields
    return (
        f"{original.mti}{fields[11]}{fields[7]}"
        f"{fields[32].rjust(11, '0')}{_FORWARDING_INSTITUTION}"
    )


def _build_fields(record: BatchRecord, moment: datetime, stan: str) -> dict[int, str]:
    """Campos del 0400 (y del 0401) de la original; los valores salen de la petición, no de los bytes."""
    original = record.request.fields
    fields = {number: original[number] for number in _COPIED_FIELDS}
    fields[7] = f"{moment.month:02d}{moment.day:02d}{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    fields[11] = stan
    fields[12] = f"{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    fields[13] = f"{moment.month:02d}{moment.day:02d}"
    fields[90] = _link_field(record.request)
    return dict(sorted(fields.items()))


def _pair(
    fields: dict[int, str], request_mti: str, response_mti: str, answered: bool
) -> tuple[Message, Message | None]:
    """Arma la petición y, si ``answered``, su respuesta (los mismos campos más DE 39 ``00``)."""
    request = Message(request_mti, fields)
    if not answered:
        return request, None
    return request, Message(response_mti, dict(sorted({**fields, 39: REVERSAL_RESPONSE_CODE}.items())))


def _round_trip(message: Message) -> tuple[bool, bytes]:
    """Codifica y decodifica; devuelve si el resultado es igual al original y los bytes."""
    try:
        wire = encode(message)
        return decode(wire) == message, wire
    except CodecError:
        return False, b""


def _choose(
    records: tuple[BatchRecord, ...],
    seed: int,
    per_mille: int,
    timeout_per_mille: int,
    retry_per_mille: int,
) -> tuple[dict[int, str], dict[int, int]]:
    """Elige ``({original_index: causa}, {original_index: reintentos})``.

    Las cancelaciones salen de las aprobadas; los timeouts, de todas las que no fueron elegidas
    como cancelación (aprobadas o declinadas); los reintentos, de los timeouts elegidos. Una sola
    ``random.Random(seed)``, en ese orden: los reintentos consumen azar al final, así que
    ``retry_per_mille`` no cambia qué registros se eligen ni sus causas, y con 0 no se consume nada.
    """
    rng = random.Random(seed)
    approved = [
        index
        for index, record in enumerate(records)
        if record.transaction.response_code == APPROVED
    ]
    voids = rng.sample(approved, len(approved) * per_mille // MAX_PER_MILLE)
    chosen = dict.fromkeys(voids, VOID_CAUSE)
    candidates = [index for index in range(len(records)) if index not in chosen]
    timeouts = rng.sample(candidates, len(candidates) * timeout_per_mille // MAX_PER_MILLE)
    chosen.update(dict.fromkeys(timeouts, TIMEOUT_CAUSE))
    timed_out = sorted(timeouts)
    retried = sorted(rng.sample(timed_out, len(timed_out) * retry_per_mille // MAX_PER_MILLE))
    retries = {index: rng.randint(1, MAX_RETRIES) for index in retried}
    return chosen, retries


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
    chosen, retries = _choose(records, seed, per_mille, timeout_per_mille, retry_per_mille)

    total = len(records)
    result = []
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
        moment = record.transaction.timestamp + _DELAYS[cause]
        stan = f"{(total + position) % 999_999 + 1:06d}"
        attempts = retries.get(original_index, 0)
        fields = _build_fields(record, moment, stan)
        request, response = _pair(
            fields, REVERSAL_REQUEST_MTI, REVERSAL_RESPONSE_MTI, attempts == 0
        )
        add(original_index, moment, cause, request, response)
        for number in range(1, attempts + 1):
            retry_moment = moment + RETRY_DELAY * number
            retry_fields = _build_fields(record, retry_moment, stan)
            request, response = _pair(
                retry_fields, RETRY_REQUEST_MTI, RETRY_RESPONSE_MTI, number == attempts
            )
            add(original_index, retry_moment, RETRY_CAUSE, request, response)
    if failed:
        raise BatchError(failed, len(result), first_index)
    return tuple(result)
