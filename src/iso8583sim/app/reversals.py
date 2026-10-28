"""Reversos 0400/0410 vinculados a un lote: cancelaciones (void) y timeouts; arma el par de cada uno."""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from iso8583sim.app.batch import APPROVED, BatchError, BatchRecord
from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import InvalidParameterError

REVERSAL_REQUEST_MTI = "0400"
REVERSAL_RESPONSE_MTI = "0410"
VOID_CAUSE = "void"
TIMEOUT_CAUSE = "timeout"
REVERSAL_CAUSE = VOID_CAUSE
REVERSAL_DELAY = timedelta(seconds=60)
TIMEOUT_DELAY = timedelta(seconds=30)
_DELAYS = {VOID_CAUSE: REVERSAL_DELAY, TIMEOUT_CAUSE: TIMEOUT_DELAY}
REVERSAL_RESPONSE_CODE = "00"
MAX_PER_MILLE = 1000
_COPIED_FIELDS = (2, 3, 4, 32, 37, 41, 42, 49)
_FORWARDING_INSTITUTION = "00000000000"


@dataclass(frozen=True)
class ReversalRecord:
    """Un reverso 0400/0410 con la posición de su original en el lote y los bytes codificados."""

    original_index: int
    timestamp: datetime
    cause: str
    request: Message
    response: Message
    request_wire: bytes
    response_wire: bytes


def _validate(
    records: object, seed: object, per_mille: object, timeout_per_mille: object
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


def _link_field(original: Message) -> str:
    """Arma el DE 90 (42 dígitos) a partir de la petición original."""
    fields = original.fields
    return (
        f"{original.mti}{fields[11]}{fields[7]}"
        f"{fields[32].rjust(11, '0')}{_FORWARDING_INSTITUTION}"
    )


def _build_messages(
    record: BatchRecord, moment: datetime, stan: str
) -> tuple[Message, Message]:
    """Construye ``(0400, 0410)`` de la original; los valores salen de la petición, no de los bytes."""
    original = record.request.fields
    fields = {number: original[number] for number in _COPIED_FIELDS}
    fields[7] = f"{moment.month:02d}{moment.day:02d}{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    fields[11] = stan
    fields[12] = f"{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    fields[13] = f"{moment.month:02d}{moment.day:02d}"
    fields[90] = _link_field(record.request)
    request_fields = dict(sorted(fields.items()))
    response_fields = dict(sorted({**fields, 39: REVERSAL_RESPONSE_CODE}.items()))
    return (
        Message(REVERSAL_REQUEST_MTI, request_fields),
        Message(REVERSAL_RESPONSE_MTI, response_fields),
    )


def _round_trip(message: Message) -> tuple[bool, bytes]:
    """Codifica y decodifica; devuelve si el resultado es igual al original y los bytes."""
    try:
        wire = encode(message)
        return decode(wire) == message, wire
    except CodecError:
        return False, b""


def _choose(
    records: tuple[BatchRecord, ...], seed: int, per_mille: int, timeout_per_mille: int
) -> dict[int, str]:
    """Elige ``{original_index: causa}``: primero las cancelaciones y luego los timeouts.

    Las cancelaciones salen de las aprobadas; los timeouts, de todas las que no fueron elegidas
    como cancelación (aprobadas o declinadas). Una sola ``random.Random(seed)``, en ese orden.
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
    return chosen


def generate_reversals(
    records: tuple[BatchRecord, ...], seed: int, per_mille: int, timeout_per_mille: int = 0
) -> tuple[ReversalRecord, ...]:
    """Genera reversos 0400/0410 por cancelación (``void``) y por timeout (``timeout``).

    Cancelaciones: ``aprobadas * per_mille // 1000``, entre las aprobadas. Timeouts:
    ``candidatas * timeout_per_mille // 1000``, entre los registros no elegidos como cancelación
    (aprobados o declinados); nadie se reversa dos veces. Todo sale de ``random.Random(seed)`` y
    se devuelve por ``original_index`` ascendente. Se procesan todos los reversos; si alguno no
    hace la ida y vuelta por el códec se lanza ``BatchError`` (``first_index`` es la posición en
    la salida, sin resultado parcial). Si a una petición elegida le falta un DE que se copia, se
    propaga ``KeyError``.
    """
    _validate(records, seed, per_mille, timeout_per_mille)
    chosen = _choose(records, seed, per_mille, timeout_per_mille)

    total = len(records)
    result = []
    failed = 0
    first_index = -1
    for position, original_index in enumerate(sorted(chosen)):
        record = records[original_index]
        cause = chosen[original_index]
        moment = record.transaction.timestamp + _DELAYS[cause]
        stan = f"{(total + position) % 999_999 + 1:06d}"
        request, response = _build_messages(record, moment, stan)
        request_ok, request_wire = _round_trip(request)
        response_ok, response_wire = _round_trip(response)
        if not (request_ok and response_ok):
            if failed == 0:
                first_index = position
            failed += 1
        result.append(
            ReversalRecord(
                original_index,
                moment,
                cause,
                request,
                response,
                request_wire,
                response_wire,
            )
        )
    if failed:
        raise BatchError(failed, len(result), first_index)
    return tuple(result)
