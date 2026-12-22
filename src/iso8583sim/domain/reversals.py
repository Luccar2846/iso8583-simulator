"""Reglas de los reversos 0400/0410 y 0401/0411: elección de originales, campos y pares de mensajes."""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from iso8583sim.domain.batch import APPROVED, BatchRecord
from iso8583sim.features.codec import Message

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
DELAYS = {VOID_CAUSE: VOID_DELAY, TIMEOUT_CAUSE: TIMEOUT_DELAY}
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



def link_field(original: Message) -> str:
    """Arma el DE 90 (42 dígitos) a partir de la petición original."""
    fields = original.fields
    return (
        f"{original.mti}{fields[11]}{fields[7]}"
        f"{fields[32].rjust(11, '0')}{_FORWARDING_INSTITUTION}"
    )


def reversal_stan(total: int, position: int) -> str:
    """STAN (DE 11) de la cadena en ``position``, de un lote de ``total`` registros; da la vuelta tras 999999."""
    return f"{(total + position) % 999_999 + 1:06d}"


def attempt_moment(original: datetime, cause: str, attempt: int) -> datetime:
    """Hora del intento ``attempt`` (0 es el 0400, 1 a 3 los 0401) de la cadena de causa ``cause``.

    ``cause`` es la causa con la que se eligió el original (``void`` o ``timeout``); otra lanza ``KeyError``.
    """
    return original + DELAYS[cause] + RETRY_DELAY * attempt


def reversal_fields(record: BatchRecord, moment: datetime, stan: str) -> dict[int, str]:
    """Campos del 0400 (y del 0401) de la original; los valores salen de la petición, no de los bytes."""
    original = record.request.fields
    fields = {number: original[number] for number in _COPIED_FIELDS}
    fields[7] = f"{moment.month:02d}{moment.day:02d}{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    fields[11] = stan
    fields[12] = f"{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    fields[13] = f"{moment.month:02d}{moment.day:02d}"
    fields[90] = link_field(record.request)
    return dict(sorted(fields.items()))


def reversal_pair(
    fields: dict[int, str], request_mti: str, response_mti: str, answered: bool
) -> tuple[Message, Message | None]:
    """Arma la petición y, si ``answered``, su respuesta (los mismos campos más DE 39 ``00``)."""
    request = Message(request_mti, fields)
    if not answered:
        return request, None
    return request, Message(response_mti, dict(sorted({**fields, 39: REVERSAL_RESPONSE_CODE}.items())))



def choose_reversals(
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

