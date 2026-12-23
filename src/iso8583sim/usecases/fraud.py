"""Inyección de fraude por monto atípico en un lote ya generado."""

from dataclasses import replace

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.fraud import (
    MAX_FRAUD_PER_MILLE,
    NOT_FRAUD,
    atypical_record,
    choose_frauds,
)
from iso8583sim.features.codec import encode
from iso8583sim.features.generation import InvalidParameterError


def inject_fraud(
    records: tuple[BatchRecord, ...], seed: int, per_mille: int
) -> tuple[BatchRecord, ...]:
    """Devuelve un lote nuevo con ``len(records) * per_mille // 1000`` fraudes por monto atípico.

    Los elegidos llevan el monto cambiado, sus dos mensajes codificados otra vez y la etiqueta de
    fraude; los demás quedan iguales con ``NOT_FRAUD``. Valida, en orden: ``records``, que no
    estén etiquetados, ``seed`` y ``per_mille``; todo con ``InvalidParameterError``.
    """
    if (
        type(records) is not tuple
        or not records
        or any(type(record) is not BatchRecord for record in records)
    ):
        raise InvalidParameterError(
            "records debe ser una tupla no vacía de BatchRecord", parameter="records"
        )
    if any(record.label is not None for record in records):
        raise InvalidParameterError("records ya está etiquetado", parameter="records")
    if type(seed) is not int:
        raise InvalidParameterError("seed debe ser un int", parameter="seed")
    if type(per_mille) is not int or not 0 <= per_mille <= MAX_FRAUD_PER_MILLE:
        raise InvalidParameterError(
            "fraud_per_mille debe ser un int entre 0 y 100", parameter="fraud_per_mille"
        )
    frauds = choose_frauds(records, seed, per_mille)
    result = []
    for index, record in enumerate(records):
        if index in frauds:
            changed = atypical_record(record, frauds[index])
            result.append(
                replace(
                    changed,
                    request_wire=encode(changed.request),
                    response_wire=encode(changed.response),
                )
            )
        else:
            result.append(replace(record, label=NOT_FRAUD))
    return tuple(result)
