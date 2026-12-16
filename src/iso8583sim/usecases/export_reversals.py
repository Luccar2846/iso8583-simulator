"""Exportación de reversos a JSON Lines (esquemas 2 y 3): un archivo aparte del de transacciones."""

from datetime import datetime
from pathlib import Path

from iso8583sim.domain.reversals import RETRY_CAUSE, ReversalRecord
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError, write_jsonl

REVERSAL_SCHEMA_VERSION = 2
RECORD_TYPE = "reversal"


def _message_to_dict(message: Message, wire: bytes) -> dict:
    """Objeto-mensaje: ``mti``, ``wire_hex`` (los bytes del registro) y ``fields`` por DE ascendente."""
    return {
        "mti": message.mti,
        "wire_hex": wire.hex(),
        "fields": {str(number): message.fields[number] for number in sorted(message.fields)},
    }


def _format_timestamp(moment: datetime) -> str:
    """Formatea ``AAAA-MM-DDThh:mm:ss`` con los campos tal cual (sin fracción ni zona)."""
    return (
        f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
        f"T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"
    )


def _validate_response(reversal: ReversalRecord, schema_version: int) -> None:
    """Filas 1 y 2 de DEF-002: coherencia de la respuesta; la primera que aplica gana."""
    if (reversal.response is None) != (reversal.response_wire is None):
        raise ExportError(
            "response y response_wire deben ser los dos None o ninguno", parameter="reversal"
        )
    if schema_version != 3 and reversal.response is None:
        raise ExportError("el esquema 2 solo describe reversos con respuesta", parameter="reversal")


def _response_to_dict(reversal: ReversalRecord) -> dict | None:
    """Objeto-mensaje de la respuesta, o ``None`` si el registro no tiene."""
    if reversal.response is None or reversal.response_wire is None:
        return None
    return _message_to_dict(reversal.response, reversal.response_wire)


def reversal_to_dict(
    reversal: ReversalRecord,
    index: int,
    *,
    schema_version: int = 2,
    retry_of: int | None = None,
) -> dict:
    """Arma el objeto de una línea del archivo de reversos (esquema 2 por defecto, o 3).

    ``index`` es la posición del reverso en la tupla exportada; ``original_index`` viaja tal
    cual del registro. En el esquema 3 se añade ``retry_of`` (argumento tal cual) entre
    ``cause`` y ``request``, y ``response`` es ``None`` si el registro no tiene respuesta.
    Valida la respuesta, en orden, con ``ExportError`` (``parameter="reversal"``): 1) ``response``
    y ``response_wire`` deben ser los dos ``None`` o ninguno; 2) el esquema 2 exige respuesta.
    No modifica el registro. ``label`` es siempre ``None`` (reservado).
    """
    _validate_response(reversal, schema_version)
    if schema_version == 3:
        return {
            "schema_version": 3,
            "record_type": RECORD_TYPE,
            "index": index,
            "original_index": reversal.original_index,
            "timestamp": _format_timestamp(reversal.timestamp),
            "cause": reversal.cause,
            "retry_of": retry_of,
            "request": _message_to_dict(reversal.request, reversal.request_wire),
            "response": _response_to_dict(reversal),
            "label": None,
        }
    return {
        "schema_version": REVERSAL_SCHEMA_VERSION,
        "record_type": RECORD_TYPE,
        "index": index,
        "original_index": reversal.original_index,
        "timestamp": _format_timestamp(reversal.timestamp),
        "cause": reversal.cause,
        "request": _message_to_dict(reversal.request, reversal.request_wire),
        "response": _response_to_dict(reversal),
        "label": None,
    }


def _validate_reversals(reversals: object, schema_version: object) -> None:
    """Filas 1 a 3 de la validación, en orden; el primero inválido gana."""
    if type(reversals) is not tuple or any(type(item) is not ReversalRecord for item in reversals):
        raise ExportError(
            "reversals debe ser una tupla de ReversalRecord", parameter="reversals"
        )
    if type(schema_version) is not int or schema_version not in (2, 3):
        raise ExportError("schema_version debe ser el entero 2 o 3", parameter="schema_version")
    if schema_version == 2:
        if any(item.response is None for item in reversals):
            raise ExportError(
                "el esquema 2 solo describe reversos con respuesta", parameter="reversals"
            )
        return
    for position, item in enumerate(reversals):
        if item.cause == RETRY_CAUSE and (
            position == 0 or reversals[position - 1].original_index != item.original_index
        ):
            raise ExportError(
                "un reintento debe ir justo después de un registro de su mismo original",
                parameter="reversals",
            )


def export_reversals_jsonl(
    path: str | Path,
    reversals: tuple[ReversalRecord, ...],
    overwrite: bool = False,
    *,
    schema_version: int = 2,
) -> int:
    """Escribe un reverso por línea (en el orden de la tupla) y devuelve cuántas líneas escribió.

    Valida primero ``reversals`` y ``schema_version`` y la coherencia del esquema
    (``ExportError`` con el nombre del parámetro); el resto de la validación y la escritura
    atómica son las de ``write_jsonl``. Las líneas se arman de forma perezosa, así que los
    errores de ``path``/``overwrite``/destino se detectan antes de serializar ninguna. En el
    esquema 3, ``retry_of`` de un reintento es el ``index`` del registro inmediatamente anterior.
    """
    _validate_reversals(reversals, schema_version)
    if schema_version == 2:
        lines = (reversal_to_dict(item, position) for position, item in enumerate(reversals))
    else:
        lines = (
            reversal_to_dict(
                item,
                position,
                schema_version=3,
                retry_of=position - 1 if item.cause == RETRY_CAUSE else None,
            )
            for position, item in enumerate(reversals)
        )
    return write_jsonl(path, lines, overwrite)
