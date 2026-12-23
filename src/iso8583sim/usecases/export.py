"""Exportación de un lote ISO 8583 a JSONL: convierte ``BatchRecord`` a dict y delega la escritura."""

from pathlib import Path

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError, write_jsonl

SCHEMA_VERSION = 1


def _message_to_dict(message: Message, wire: bytes) -> dict:
    """Objeto-mensaje: MTI, bytes en hex minúscula y campos en orden numérico ascendente."""
    return {
        "mti": message.mti,
        "wire_hex": wire.hex(),
        "fields": {str(de): message.fields[de] for de in sorted(message.fields)},
    }


def _label_to_dict(record: BatchRecord) -> dict | None:
    """``None`` si el registro no tiene etiqueta; si la tiene, ``{"fraud", "pattern"}``."""
    label = record.label
    if label is None:
        return None
    return {"fraud": label.fraud, "pattern": label.pattern}


def record_to_dict(record: BatchRecord, index: int) -> dict:
    """Convierte un registro del lote en el dict de una línea JSONL (claves en orden de contrato)."""
    ts = record.transaction.timestamp
    return {
        "schema_version": SCHEMA_VERSION,
        "index": index,
        "timestamp": (
            f"{ts.year:04d}-{ts.month:02d}-{ts.day:02d}T{ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}"
        ),
        "request": _message_to_dict(record.request, record.request_wire),
        "response": _message_to_dict(record.response, record.response_wire),
        "label": _label_to_dict(record),
    }


def export_batch_jsonl(
    path: str | Path, records: tuple[BatchRecord, ...], overwrite: bool = False
) -> int:
    """Exporta el lote a ``path``, una línea por transacción; devuelve las líneas escritas.

    Valida ``records`` antes que nada (el primero inválido gana) y delega el resto en
    ``write_jsonl``. No regenera nada: exporta lo que recibe.
    """
    if (
        type(records) is not tuple
        or not records
        or any(type(record) is not BatchRecord for record in records)
    ):
        raise ExportError(
            "records debe ser una tupla no vacía de BatchRecord", parameter="records"
        )
    lines = (record_to_dict(record, index) for index, record in enumerate(records))
    return write_jsonl(path, lines, overwrite)
