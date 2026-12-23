"""Inyección de fraude etiquetado (monto atípico y ráfaga) en un lote ya generado."""

from dataclasses import replace

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.fraud import (
    MAX_FRAUD_PER_MILLE,
    NOT_FRAUD,
    FraudRates,
    atypical_record,
    burst_record,
    choose_bursts,
    choose_frauds,
)
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.usecases.batch import BatchError, round_trip


def _validate_rates(rates: object) -> None:
    """Valida las tasas, en orden: el tipo, cada tasa y que la suma no pase del máximo."""
    if type(rates) is not FraudRates:
        raise InvalidParameterError("rates debe ser un FraudRates", parameter="rates")
    for value, name in ((rates.atypical, "fraud_per_mille"), (rates.burst, "burst_per_mille")):
        if type(value) is not int or not 0 <= value <= MAX_FRAUD_PER_MILLE:
            raise InvalidParameterError(
                f"{name} debe ser un int entre 0 y {MAX_FRAUD_PER_MILLE}", parameter=name
            )
    if rates.atypical + rates.burst > MAX_FRAUD_PER_MILLE:
        raise InvalidParameterError(
            f"fraud_per_mille y burst_per_mille no pueden sumar más de {MAX_FRAUD_PER_MILLE}",
            parameter="burst_per_mille",
        )


def inject_fraud(
    records: tuple[BatchRecord, ...], seed: int, rates: FraudRates
) -> tuple[BatchRecord, ...]:
    """Devuelve un lote nuevo con fraude por ráfaga y por monto atípico, según ``rates``.

    Hay ``len(records) * rates.burst // 1000`` compras en ráfaga y
    ``len(records) * rates.atypical // 1000`` con monto atípico, sin solaparse: primero se arman
    las ráfagas y el monto atípico elige entre el resto. Los elegidos llevan sus cambios, sus dos
    mensajes codificados otra vez y la etiqueta de fraude; los demás quedan iguales con
    ``NOT_FRAUD``. Valida, en orden: ``records``, que no estén etiquetados, ``seed`` y ``rates``;
    todo con ``InvalidParameterError``. Cada mensaje rehecho pasa por ``round_trip``; se procesan
    todos los elegidos y, si alguno falla, se lanza ``BatchError`` (paso ``fraude``) con la cantidad
    de registros que fallaron y el índice del primero en el lote.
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
    _validate_rates(rates)
    bursts = choose_bursts(records, seed, rates.burst)
    frauds = choose_frauds(records, seed, rates.atypical, frozenset(bursts))
    result = []
    failed = 0
    first_index = -1
    for index, record in enumerate(records):
        if index in bursts or index in frauds:
            if index in bursts:
                changed = burst_record(record, *bursts[index])
            else:
                changed = atypical_record(record, frauds[index])
            request_ok, request_wire = round_trip(changed.request)
            response_ok, response_wire = round_trip(changed.response)
            if not (request_ok and response_ok):
                if failed == 0:
                    first_index = index
                failed += 1
            result.append(replace(changed, request_wire=request_wire, response_wire=response_wire))
        else:
            result.append(replace(record, label=NOT_FRAUD))
    if failed:
        raise BatchError(failed, len(records), first_index, "fraude")
    return tuple(result)
