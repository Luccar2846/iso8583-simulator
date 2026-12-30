"""Reglas de las recargas, de la compra de paquetes y de sus reversos: causas de respuesta, códigos neutros y saldo en memoria."""

from dataclasses import dataclass, field, fields
from enum import Enum

from iso8583sim.features.generation import InvalidParameterError


class Cause(Enum):
    """Causa de la respuesta a una operación; el valor es su nombre en minúsculas."""

    APPROVED = "approved"
    PLATFORM_UNAVAILABLE = "platform_unavailable"
    DATABASE_UNAVAILABLE = "database_unavailable"
    INVALID_DATETIME = "invalid_datetime"
    MERCHANT_BLOCKED = "merchant_blocked"
    INVALID_DN = "invalid_dn"
    INVALID_PACKAGE = "invalid_package"
    INVALID_AMOUNT = "invalid_amount"
    INSUFFICIENT_BALANCE = "insufficient_balance"
    REVERSAL_MISMATCH = "reversal_mismatch"
    ALREADY_REVERSED = "already_reversed"


class OperationKind(Enum):
    """Tipo de operación: recarga o compra de paquete."""

    RECHARGE = "recharge"
    PACKAGE = "package"


NEUTRAL_CODES: tuple[tuple[Cause, str], ...] = (
    (Cause.APPROVED, "00"),
    (Cause.PLATFORM_UNAVAILABLE, "R1"),
    (Cause.DATABASE_UNAVAILABLE, "R2"),
    (Cause.INVALID_DATETIME, "R3"),
    (Cause.MERCHANT_BLOCKED, "R4"),
    (Cause.INVALID_DN, "R5"),
    (Cause.INVALID_PACKAGE, "R6"),
    (Cause.INVALID_AMOUNT, "R7"),
    (Cause.INSUFFICIENT_BALANCE, "R8"),
    (Cause.REVERSAL_MISMATCH, "R9"),
    (Cause.ALREADY_REVERSED, "RA"),
)
MAX_OPERATION_AMOUNT = 999_999_999_999
_DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


@dataclass(frozen=True)
class Subscriber:
    """Número (DN) dado de alta y su saldo en unidades menores."""

    dn: str = field(repr=False)
    balance: int


@dataclass(frozen=True)
class Package:
    """Paquete que se puede comprar: su código y su precio en unidades menores."""

    code: str
    price: int


@dataclass(frozen=True)
class Catalog:
    """Datos de prueba de la plataforma: números, paquetes, montos de recarga y comercios bloqueados."""

    subscribers: tuple[Subscriber, ...]
    packages: tuple[Package, ...]
    recharge_amounts: tuple[int, ...]
    blocked_merchants: tuple[str, ...]


@dataclass(frozen=True)
class Operation:
    """Operación ya leída. Fechas como texto: ``MMDDhhmmss``, ``hhmmss`` y ``MMDD``."""

    kind: OperationKind
    dn: str = field(repr=False)
    amount: int
    merchant: str
    package: str | None
    transmitted_at: str
    local_time: str
    local_date: str
    trace: str


@dataclass(frozen=True)
class Reversal:
    """Reverso: los seis datos de la operación original y los tres tiempos del propio reverso."""

    kind: OperationKind
    dn: str = field(repr=False)
    amount: int
    merchant: str
    original_trace: str
    original_transmitted_at: str
    transmitted_at: str
    local_time: str
    local_date: str


def _is_int(value: object, low: int, high: int | None) -> bool:
    """Entero exacto (no ``bool``) dentro de ``[low, high]``; sin tope superior si ``high`` es ``None``."""
    return type(value) is int and value >= low and (high is None or value <= high)


def _is_text(value: object) -> bool:
    """Texto exacto y no vacío."""
    return type(value) is str and value != ""


def _is_digits(value: object, low: int, high: int) -> bool:
    """Texto exacto de ``low`` a ``high`` dígitos ASCII."""
    return type(value) is str and low <= len(value) <= high and value.isascii() and value.isdigit()


def _bad_code(code: object) -> bool:
    """Verdadero si no son 2 letras o dígitos ASCII."""
    return not (type(code) is str and len(code) == 2 and code.isascii() and code.isalnum())


def response_codes(codes: dict[Cause, str]) -> dict[Cause, str]:
    """Valida una tabla de códigos de respuesta, una por causa, y devuelve una copia."""
    if type(codes) is not dict or len(codes) != len(Cause) or set(codes) != set(Cause):
        raise InvalidParameterError("codes debe ser un dict con exactamente una entrada por causa", parameter="codes")
    for cause in Cause:
        if _bad_code(codes[cause]):
            raise InvalidParameterError(
                f"el código de {cause.value} debe tener 2 letras o dígitos ASCII", parameter="codes"
            )
    if codes[Cause.APPROVED] != "00":
        raise InvalidParameterError("el código de approved debe ser 00", parameter="codes")
    if len(set(codes.values())) != len(codes):
        raise InvalidParameterError("dos causas no pueden tener el mismo código", parameter="codes")
    return dict(codes)


def _subscribers_ok(items: object) -> bool:
    """Tupla de ``Subscriber`` con DN válidos y sin repetir, y saldos enteros no negativos."""
    if type(items) is not tuple:
        return False
    if not all(type(s) is Subscriber and _is_digits(s.dn, 1, 19) and _is_int(s.balance, 0, None) for s in items):
        return False
    return len({s.dn for s in items}) == len(items)


def _packages_ok(items: object) -> bool:
    """Tupla de ``Package`` con códigos de texto sin repetir y precios válidos."""
    if type(items) is not tuple:
        return False
    if not all(
        type(p) is Package and _is_text(p.code) and _is_int(p.price, 1, MAX_OPERATION_AMOUNT) for p in items
    ):
        return False
    return len({p.code for p in items}) == len(items)


def _amounts_ok(items: object) -> bool:
    """Tupla de enteros entre 1 y ``MAX_OPERATION_AMOUNT``."""
    return type(items) is tuple and all(_is_int(a, 1, MAX_OPERATION_AMOUNT) for a in items)


def _merchants_ok(items: object) -> bool:
    """Tupla de textos no vacíos."""
    return type(items) is tuple and all(_is_text(m) for m in items)


def _check_catalog(catalog: object) -> None:
    """Valida el catálogo en el orden del contrato."""
    if type(catalog) is not Catalog:
        raise InvalidParameterError("catalog debe ser un Catalog", parameter="catalog")
    checks = (
        ("subscribers", _subscribers_ok(catalog.subscribers)),
        ("packages", _packages_ok(catalog.packages)),
        ("recharge_amounts", _amounts_ok(catalog.recharge_amounts)),
        ("blocked_merchants", _merchants_ok(catalog.blocked_merchants)),
    )
    for name, ok in checks:
        if not ok:
            raise InvalidParameterError(f"{name} no es válido en el catálogo", parameter=name)


def _operation_field_ok(operation: Operation | Reversal, name: str) -> bool:
    """Verdadero si el campo de la operación o del reverso tiene el tipo que pide el contrato."""
    value = getattr(operation, name)
    if name == "kind":
        return type(value) is OperationKind
    if name == "amount":
        return _is_int(value, 0, MAX_OPERATION_AMOUNT)
    if name == "package":
        return value is None or type(value) is str
    return type(value) is str


def _check_operation(operation: object, fault: object) -> None:
    """Valida la operación campo por campo y luego la falla forzada."""
    if type(operation) is not Operation:
        raise InvalidParameterError("operation debe ser una Operation", parameter="operation")
    names = ("kind", "dn", "amount", "merchant", "package", "transmitted_at", "local_time", "local_date", "trace")
    for name in names:
        if not _operation_field_ok(operation, name):
            raise InvalidParameterError(f"{name} no es válido en la operación", parameter=name)
    _check_fault(fault)


def _check_fault(fault: object) -> None:
    """La falla forzada es ``None`` o una de las dos causas de indisponibilidad."""
    if fault is not None and fault is not Cause.PLATFORM_UNAVAILABLE and fault is not Cause.DATABASE_UNAVAILABLE:
        raise InvalidParameterError("fault debe ser platform_unavailable o database_unavailable", parameter="fault")


def _check_reversal(reversal: object, fault: object) -> None:
    """Valida el reverso campo por campo, en el orden de la clase, y luego la falla forzada."""
    if type(reversal) is not Reversal:
        raise InvalidParameterError("reversal debe ser un Reversal", parameter="reversal")
    for item in fields(Reversal):
        if not _operation_field_ok(reversal, item.name):
            raise InvalidParameterError(f"{item.name} no es válido en el reverso", parameter=item.name)
    _check_fault(fault)


def _valid_date(text: str) -> bool:
    """``MMDD`` existente en el calendario; el 29 de febrero existe siempre."""
    month, day = int(text[:2]), int(text[2:])
    return 1 <= month <= 12 and 1 <= day <= _DAYS_IN_MONTH[month - 1]


def _valid_time(text: str) -> bool:
    """``hhmmss`` existente: horas menores que 24, minutos y segundos menores que 60."""
    return int(text[:2]) < 24 and int(text[2:4]) < 60 and int(text[4:]) < 60


def _datetime_is_valid(operation: Operation | Reversal) -> bool:
    """Los tres campos de tiempo de la operación o del reverso, cada uno por separado."""
    return (
        _is_digits(operation.transmitted_at, 10, 10)
        and _valid_date(operation.transmitted_at[:4])
        and _valid_time(operation.transmitted_at[4:])
        and _is_digits(operation.local_time, 6, 6)
        and _valid_time(operation.local_time)
        and _is_digits(operation.local_date, 4, 4)
        and _valid_date(operation.local_date)
    )


def _original_key(source: Operation | Reversal) -> tuple[OperationKind, str, int, str, str, str]:
    """Los seis datos que identifican la operación original de un reverso."""
    if isinstance(source, Operation):
        return (source.kind, source.dn, source.amount, source.merchant, source.trace, source.transmitted_at)
    return (
        source.kind,
        source.dn,
        source.amount,
        source.merchant,
        source.original_trace,
        source.original_transmitted_at,
    )


class Platform:
    """Plataforma de recargas de prueba: decide cada operación y lleva el saldo de cada número en memoria."""

    def __init__(self, catalog: Catalog) -> None:
        """Valida el catálogo y copia los saldos; cada plataforma lleva los suyos."""
        _check_catalog(catalog)
        self._balances = {s.dn: s.balance for s in catalog.subscribers}
        self._prices = {p.code: p.price for p in catalog.packages}
        self._amounts = frozenset(catalog.recharge_amounts)
        self._blocked = frozenset(catalog.blocked_merchants)
        # por original: aprobaciones que aún admiten reverso (0 si ya se reversaron todas)
        self._pending: dict[tuple[OperationKind, str, int, str, str, str], int] = {}

    def balance(self, dn: str) -> int:
        """Saldo actual del número; ``KeyError`` si no está dado de alta."""
        if dn not in self._balances:
            raise KeyError("dn no está dado de alta")
        return self._balances[dn]

    def _bad_package(self, operation: Operation) -> bool:
        """Compra de paquete cuyo código es ``None`` o no está en el catálogo."""
        return operation.kind is OperationKind.PACKAGE and operation.package not in self._prices

    def _bad_amount(self, operation: Operation) -> bool:
        """Monto distinto del precio (paquete) o fuera de la lista (recarga)."""
        if operation.kind is OperationKind.PACKAGE:
            return operation.package is None or operation.amount != self._prices[operation.package]
        return operation.amount not in self._amounts

    def _short_balance(self, operation: Operation) -> bool:
        """Compra de paquete cuyo monto supera el saldo."""
        return operation.kind is OperationKind.PACKAGE and operation.amount > self._balances[operation.dn]

    def process(self, operation: Operation, fault: Cause | None = None) -> Cause:
        """Devuelve la causa de la primera regla que se cumple; solo la aprobada mueve el saldo."""
        _check_operation(operation, fault)
        if fault is not None:
            return fault
        rules = (
            (Cause.INVALID_DATETIME, not _datetime_is_valid(operation)),
            (Cause.MERCHANT_BLOCKED, operation.merchant in self._blocked),
            (Cause.INVALID_DN, operation.dn not in self._balances),
            (Cause.INVALID_PACKAGE, self._bad_package(operation)),
        )
        for cause, applies in rules:
            if applies:
                return cause
        if self._bad_amount(operation):
            return Cause.INVALID_AMOUNT
        if self._short_balance(operation):
            return Cause.INSUFFICIENT_BALANCE
        sign = 1 if operation.kind is OperationKind.RECHARGE else -1
        self._balances[operation.dn] += sign * operation.amount
        key = _original_key(operation)
        self._pending[key] = self._pending.get(key, 0) + 1
        return Cause.APPROVED

    def reverse(self, reversal: Reversal, fault: Cause | None = None) -> Cause:
        """Decide un reverso comparándolo con las operaciones aprobadas; solo el aprobado mueve el saldo."""
        _check_reversal(reversal, fault)
        if fault is not None:
            return fault
        if not _datetime_is_valid(reversal):
            return Cause.INVALID_DATETIME
        key = _original_key(reversal)
        if key not in self._pending:
            return Cause.REVERSAL_MISMATCH
        if self._pending.get(key, 0) == 0:
            return Cause.ALREADY_REVERSED
        if reversal.kind is OperationKind.RECHARGE and reversal.amount > self._balances[reversal.dn]:
            return Cause.INSUFFICIENT_BALANCE
        sign = -1 if reversal.kind is OperationKind.RECHARGE else 1
        self._balances[reversal.dn] += sign * reversal.amount
        self._pending[key] -= 1
        return Cause.APPROVED
