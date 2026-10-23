"""Exportación del lote a JSONL: convierte cada ``BatchRecord`` en un ``dict`` y lo escribe."""

from pathlib import Path

from iso8583sim.app.batch import BatchRecord
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError, write_jsonl

SCHEMA_VERSION = 1


def _message_to_dict(message: Message, wire: bytes) -> dict:
    """Objeto-mensaje: MTI, bytes en hex minúscula y campos en orden numérico de DE."""
    return {
        "mti": message.mti,
        "wire_hex": wire.hex(),
        "fields": {str(de): value for de, value in sorted(message.fields.items())},
    }


def record_to_dict(record: BatchRecord, index: int) -> dict:
    """Convierte un registro del lote en el objeto de una línea JSONL (claves en orden fijo)."""
    ts = record.transaction.timestamp
    return {
        "schema_version": SCHEMA_VERSION,
        "index": index,
        "timestamp": (
            f"{ts.year:04d}-{ts.month:02d}-{ts.day:02d}"
            f"T{ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}"
        ),
        "request": _message_to_dict(record.request, record.request_wire),
        "response": _message_to_dict(record.response, record.response_wire),
        "label": None,
    }


def export_batch_jsonl(
    path: str | Path, records: tuple[BatchRecord, ...], overwrite: bool = False
) -> int:
    """Escribe el lote en ``path`` (una línea por transacción) y devuelve las líneas escritas."""
    if (
        type(records) is not tuple
        or not records
        or any(type(record) is not BatchRecord for record in records)
    ):
        raise ExportError(
            "records debe ser una tupla no vacía de BatchRecord", parameter="records"
        )
    return write_jsonl(
        path,
        (record_to_dict(record, index) for index, record in enumerate(records)),
        overwrite,
    )
