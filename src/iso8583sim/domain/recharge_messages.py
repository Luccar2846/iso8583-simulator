"""Mensajes ISO 8583 de las recargas: lee un 0200, 0400 o 0401, lo decide con las reglas y arma la respuesta."""

from dataclasses import dataclass, field

from iso8583sim.domain.recharges import (
    NEUTRAL_CODES,
    Catalog,
    Cause,
    Operation,
    OperationKind,
    Platform,
    Reversal,
    response_codes,
)
from iso8583sim.features.codec import CodecError, Message, encode
from iso8583sim.shared import Iso8583SimError

_RESPONSE_MTI = {"0200": "0210", "0400": "0410", "0401": "0411"}
_COPIED_FIELDS = (2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49)
_KINDS = {"21": OperationKind.RECHARGE, "00": OperationKind.PACKAGE}
_ORIGINAL_MTI = "0200"
_NO_TRACE = ""


class RechargeRequestError(Iso8583SimError, ValueError):
    """La petición no se puede responder; ``field`` es el DE causante si aplica."""

    def __init__(self, message: str, field: int | None = None) -> None:
        """Guarda el mensaje y el DE causante."""
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class RechargeAnswer:
    """Respuesta ISO 8583 y causa que la originó; el ``repr`` no muestra el mensaje."""

    response: Message = field(repr=False)
    cause: Cause


def _check_request(request: object) -> Message:
    """Valida la petición en el orden del contrato y devuelve el mensaje."""
    if not isinstance(request, Message):
        raise RechargeRequestError("la petición debe ser un Message")
    try:
        encode(request)
    except CodecError as exc:
        raise RechargeRequestError("la petición no es válida para el códec", exc.field) from exc
    if request.mti not in _RESPONSE_MTI:
        raise RechargeRequestError("la petición debe ser 0200, 0400 o 0401")
    if request.fields[3][:2] not in _KINDS:
        raise RechargeRequestError("DE 3 no es de recarga ni de paquete", 3)
    return request


def _read_operation(fields: dict[int, str]) -> Operation:
    """Lee un 0200 ya validado."""
    kind = _KINDS[fields[3][:2]]
    return Operation(
        kind=kind,
        dn=fields[2],
        amount=int(fields[4]),
        merchant=fields[42].rstrip(" "),
        package=fields.get(48) if kind is OperationKind.PACKAGE else None,
        transmitted_at=fields[7],
        local_time=fields[12],
        local_date=fields[13],
        trace=fields[11],
    )


def _read_reversal(fields: dict[int, str]) -> Reversal:
    """Lee un 0400 o 0401 ya validado; un MTI original distinto de 0200 no deja traza que coincida."""
    link = fields[90]
    return Reversal(
        kind=_KINDS[fields[3][:2]],
        dn=fields[2],
        amount=int(fields[4]),
        merchant=fields[42].rstrip(" "),
        original_trace=link[4:10] if link[:4] == _ORIGINAL_MTI else _NO_TRACE,
        original_transmitted_at=link[10:20],
        transmitted_at=fields[7],
        local_time=fields[12],
        local_date=fields[13],
    )


class RechargeResponder:
    """Responde mensajes de recarga con una sola plataforma: recuerda sus saldos y sus operaciones."""

    def __init__(self, catalog: Catalog, codes: dict[Cause, str] | None = None) -> None:
        """Valida el catálogo y después la tabla de códigos; sin tabla usa los neutros."""
        self._platform = Platform(catalog)
        self._codes = response_codes(dict(NEUTRAL_CODES) if codes is None else codes)
        self._approved_purchases = 0

    def _decide(self, request: Message, fault: Cause | None) -> Cause:
        """Decide la petición con la plataforma."""
        if request.mti == _ORIGINAL_MTI:
            return self._platform.process(_read_operation(request.fields), fault)
        return self._platform.reverse(_read_reversal(request.fields), fault)

    def respond(self, request: Message, fault: Cause | None = None) -> RechargeAnswer:
        """Decide el 0200, 0400 o 0401 y arma su respuesta; la petición no se modifica."""
        message = _check_request(request)
        cause = self._decide(message, fault)
        if message.mti == _ORIGINAL_MTI:
            response = {number: message.fields[number] for number in _COPIED_FIELDS}
        else:
            response = dict(message.fields)
        response[39] = self._codes[cause]
        if message.mti == _ORIGINAL_MTI and cause is Cause.APPROVED:
            self._approved_purchases += 1
            response[38] = f"{self._approved_purchases:06d}"
        answer = Message(_RESPONSE_MTI[message.mti], dict(sorted(response.items())))
        return RechargeAnswer(answer, cause)
