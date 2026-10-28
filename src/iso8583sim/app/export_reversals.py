"""Exportación de reversos a JSON Lines (esquema 2): un archivo aparte del de transacciones."""

from pathlib import Path

from iso8583sim.app.reversals import ReversalRecord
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


def _format_timestamp(moment: object) -> str:
    """Formatea ``AAAA-MM-DDThh:mm:ss`` con los campos tal cual (sin fracción ni zona)."""
    return (
        f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
        f"T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"
    )


def reversal_to_dict(reversal: ReversalRecord, index: int) -> dict:
    """Arma el objeto de una línea del archivo de reversos (esquema 2).

    ``index`` es la posición del reverso en la tupla exportada; ``original_index`` viaja tal
    cual del registro. No valida sus argumentos ni modifica el registro. ``label`` es siempre
    ``None`` (reservado).
    """
    return {
        "schema_version": REVERSAL_SCHEMA_VERSION,
        "record_type": RECORD_TYPE,
        "index": index,
        "original_index": reversal.original_index,
        "timestamp": _format_timestamp(reversal.timestamp),
        "cause": reversal.cause,
        "request": _message_to_dict(reversal.request, reversal.request_wire),
        "response": _message_to_dict(reversal.response, reversal.response_wire),
        "label": None,
    }


def export_reversals_jsonl(
    path: str | Path, reversals: tuple[ReversalRecord, ...], overwrite: bool = False
) -> int:
    """Escribe un reverso por línea (en el orden de la tupla) y devuelve cuántas líneas escribió.

    Valida primero ``reversals`` (``ExportError`` con ``parameter="reversals"``); el resto de la
    validación y la escritura atómica son las de ``write_jsonl``. Las líneas se arman de forma
    perezosa, así que los errores de ``path``/``overwrite``/destino se detectan antes de
    serializar ninguna.
    """
    if type(reversals) is not tuple or any(type(item) is not ReversalRecord for item in reversals):
        raise ExportError(
            "reversals debe ser una tupla de ReversalRecord", parameter="reversals"
        )
    lines = (reversal_to_dict(item, position) for position, item in enumerate(reversals))
    return write_jsonl(path, lines, overwrite)
