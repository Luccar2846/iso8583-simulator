"""Autorizador por reglas: decide el DE 39 de un 0200 y lleva el estado de las cuentas en memoria."""

from dataclasses import dataclass

from iso8583sim.features.codec import CodecError, Message, encode
from iso8583sim.shared import Iso8583SimError

STATUSES = ("active", "blocked", "lost", "stolen")

_DIGITS = frozenset("0123456789")
_COPIED_FIELDS = (2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49)
_STATUS_CODES = (("lost", "41"), ("stolen", "43"), ("blocked", "62"))
_PURCHASE = "00"
_ATM = "01"
_ECOM_CONDITION = "59"
_NOT_FOUND = "25"
_REVERSAL_OK = "00"
_NO_FORWARDER = "0" * 11


@dataclass(frozen=True)
class Account:
    """Cuenta sintética; los montos van en unidades menores de su moneda."""

    pan: str
    status: str
    currency: str
    available: int
    ecom_enabled: bool
    atm_daily_limit: int


class InvalidAccountError(Iso8583SimError, ValueError):
    """Una cuenta (o la tupla de cuentas) no cumple la validación."""

    def __init__(self, message: str, index: int | None, field: str) -> None:
        super().__init__(message)
        self.index = index
        self.field = field


class InvalidRequestError(Iso8583SimError, ValueError):
    """La petición no es un 0200 (o 0400) válido para el códec."""


@dataclass(frozen=True)
class _Original:
    """Lo que el autorizador recuerda de un 0200 que decidió."""

    pan: str
    kind: str
    amount: int
    local_date: str
    approved: bool


def _link_key(mti: str, fields: dict[int, str]) -> str:
    """DE 90 que corresponde a una petición original (42 dígitos)."""
    return f"{mti}{fields[11]}{fields[7]}{fields[32].rjust(11, '0')}{_NO_FORWARDER}"


def _is_digits(value: object, min_len: int, max_len: int) -> bool:
    return (
        type(value) is str
        and min_len <= len(value) <= max_len
        and all(char in _DIGITS for char in value)
    )


def _is_amount(value: object) -> bool:
    return type(value) is int and value >= 0


def _first_failure(account: Account) -> str | None:  # noqa: PLR0911
    """Devuelve el ``field`` de la primera fila 3 a 8 que falla, o ``None``."""
    if not _is_digits(account.pan, 1, 19):
        return "pan"
    if type(account.status) is not str or account.status not in STATUSES:
        return "status"
    if not _is_digits(account.currency, 3, 3):
        return "currency"
    if not _is_amount(account.available):
        return "available"
    if type(account.ecom_enabled) is not bool:
        return "ecom_enabled"
    if not _is_amount(account.atm_daily_limit):
        return "atm_daily_limit"
    return None


class Authorizer:
    """Motor de reglas sobre cuentas en memoria; solo una aprobación cambia el estado."""

    def __init__(self, accounts: tuple[Account, ...]) -> None:
        if type(accounts) is not tuple:
            raise InvalidAccountError("accounts debe ser una tupla", None, "accounts")
        seen: set[str] = set()
        for index, account in enumerate(accounts):
            if type(account) is not Account:
                raise InvalidAccountError("Se esperaba una Account", index, "account")
            failed = _first_failure(account)
            if failed is not None:
                raise InvalidAccountError(f"Cuenta inválida: {failed}", index, failed)
            if account.pan in seen:
                raise InvalidAccountError("PAN repetido", index, "pan")
            seen.add(account.pan)
        self._accounts = {account.pan: account for account in accounts}
        self._available = {account.pan: account.available for account in accounts}
        self._atm_used: dict[tuple[str, str], int] = {}
        self._approvals = 0
        self._originals: dict[str, _Original] = {}
        self._reversed: set[str] = set()

    def available(self, pan: str) -> int:
        """Disponible actual del PAN; ``KeyError`` si no tiene cuenta."""
        return self._available[pan]

    def atm_used(self, pan: str, local_date: str) -> int:
        """Retiros ATM aprobados del PAN con ese DE 13; ``KeyError`` si no hay cuenta."""
        if pan not in self._accounts:
            raise KeyError(pan)
        return self._atm_used.get((pan, local_date), 0)

    def _decide(self, fields: dict[int, str]) -> str:  # noqa: C901, PLR0911
        account = self._accounts.get(fields[2])
        if account is None:
            return "14"
        for status, code in _STATUS_CODES:
            if account.status == status:
                return code
        kind = fields[3][:2]
        amount = int(fields[4])
        if kind not in (_PURCHASE, _ATM):
            return "12"
        if amount == 0:
            return "13"
        if fields[49] != account.currency:
            return "57"
        if fields[25] == _ECOM_CONDITION and not account.ecom_enabled:
            return "57"
        if kind == _ATM:
            used = self._atm_used.get((account.pan, fields[13]), 0)
            if used + amount > account.atm_daily_limit:
                return "61"
        if amount > self._available[account.pan]:
            return "51"
        return "00"

    def authorize(self, request: Message) -> Message:
        """Decide el 0200 y devuelve el 0210; si aprueba, actualiza el estado."""
        if type(request) is not Message or request.mti != "0200":
            raise InvalidRequestError("Se esperaba un Message 0200")
        try:
            encode(request)
        except CodecError as exc:
            raise InvalidRequestError("El 0200 no es válido para el códec") from exc
        fields = request.fields
        code = self._decide(fields)
        response = {number: fields[number] for number in _COPIED_FIELDS}
        response[39] = code
        approved = code == "00"
        self._originals[_link_key(request.mti, fields)] = _Original(
            pan=fields[2],
            kind=fields[3][:2],
            amount=int(fields[4]),
            local_date=fields[13],
            approved=approved,
        )
        if approved:
            self._apply(fields)
            self._approvals += 1
            response[38] = f"{self._approvals:06d}"
        return Message("0210", dict(sorted(response.items())))

    def _apply(self, fields: dict[int, str]) -> None:
        pan = fields[2]
        amount = int(fields[4])
        self._available[pan] -= amount
        if fields[3][:2] == _ATM:
            key = (pan, fields[13])
            self._atm_used[key] = self._atm_used.get(key, 0) + amount

    def _undo(self, original: _Original) -> None:
        self._available[original.pan] += original.amount
        if original.kind == _ATM:
            key = (original.pan, original.local_date)
            self._atm_used[key] = self._atm_used.get(key, 0) - original.amount

    def reverse(self, request: Message) -> Message:
        """Procesa el 0400 de una original que este autorizador decidió y devuelve el 0410."""
        if type(request) is not Message or request.mti != "0400":
            raise InvalidRequestError("Se esperaba un Message 0400")
        try:
            encode(request)
        except CodecError as exc:
            raise InvalidRequestError("El 0400 no es válido para el códec") from exc
        fields = request.fields
        link = fields[90]
        original = self._originals.get(link)
        if original is None:
            code = _NOT_FOUND
        else:
            code = _REVERSAL_OK
            if original.approved and link not in self._reversed:
                self._undo(original)
                self._reversed.add(link)
        response = {number: fields[number] for number in (*_COPIED_FIELDS, 90)}
        response[39] = code
        return Message("0410", dict(sorted(response.items())))
