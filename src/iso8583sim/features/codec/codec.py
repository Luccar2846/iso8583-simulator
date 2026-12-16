"""Syntactic ISO 8583:1987 codec for the neutral v1 profile."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, NoReturn

from .errors import CodecError
from .message import Message


@dataclass(frozen=True)
class FieldSpec:
    kind: Literal["n", "an", "ans"]
    length: int
    variable: Literal[None, "LL", "LLL"]
    allowed: frozenset[str]
    required: frozenset[str]
    conditional_38: bool = False


ALL = frozenset({"0200", "0210", "0400", "0410", "0401", "0411"})
RESPONSES = frozenset({"0210", "0410", "0411"})
AUTH_RESPONSES = frozenset({"0210"})
PURCHASE = frozenset({"0200"})
REVERSAL = frozenset({"0400", "0410", "0401", "0411"})
PROFILE: dict[int, FieldSpec] = {
    2: FieldSpec("n", 19, "LL", ALL, ALL),
    3: FieldSpec("n", 6, None, ALL, ALL),
    4: FieldSpec("n", 12, None, ALL, ALL),
    7: FieldSpec("n", 10, None, ALL, ALL),
    11: FieldSpec("n", 6, None, ALL, ALL),
    12: FieldSpec("n", 6, None, ALL, ALL),
    13: FieldSpec("n", 4, None, ALL, ALL),
    18: FieldSpec("n", 4, None, ALL, PURCHASE),
    22: FieldSpec("n", 3, None, ALL, PURCHASE),
    25: FieldSpec("n", 2, None, ALL, PURCHASE),
    32: FieldSpec("n", 11, "LL", ALL, ALL),
    37: FieldSpec("an", 12, None, ALL, ALL),
    38: FieldSpec("an", 6, None, AUTH_RESPONSES, frozenset(), conditional_38=True),
    39: FieldSpec("an", 2, None, RESPONSES, RESPONSES),
    41: FieldSpec("ans", 8, None, ALL, ALL),
    42: FieldSpec("ans", 15, None, ALL, ALL),
    48: FieldSpec("ans", 999, "LLL", frozenset({"0200", "0210"}), frozenset()),
    49: FieldSpec("n", 3, None, ALL, ALL),
    90: FieldSpec("n", 42, None, REVERSAL, REVERSAL),
}
MTIS = ALL


def _fail(message: str, field: int | None = None) -> NoReturn:
    raise CodecError(message, field)


def _valid_characters(value: str, kind: str) -> bool:
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError:
        return False
    if kind == "n":
        return all(0x30 <= byte <= 0x39 for byte in encoded)
    if kind == "an":
        return all(
            0x30 <= byte <= 0x39
            or 0x41 <= byte <= 0x5A
            or 0x61 <= byte <= 0x7A
            or byte == 0x20
            for byte in encoded
        )
    return all(0x20 <= byte <= 0x7E for byte in encoded)


def _check_value(field: int, value: str, spec: FieldSpec) -> None:
    if not isinstance(value, str):
        _fail("El valor del campo debe ser str", field)
    if not value:
        _fail("El campo no puede estar vacío", field)
    if not _valid_characters(value, spec.kind):
        _fail(f"El campo no cumple el juego de caracteres {spec.kind}", field)
    if spec.variable is None:
        if len(value) != spec.length:
            _fail(f"Longitud fija inválida: se esperan {spec.length} caracteres", field)
    elif len(value) > spec.length:
        _fail(f"Longitud variable supera el máximo {spec.length}", field)
    if spec.variable == "LL" and len(value) > 99:
        _fail("Longitud LL no cabe en dos dígitos", field)
    if spec.variable == "LLL" and len(value) > 999:
        _fail("Longitud LLL no cabe en tres dígitos", field)


def _validate_fields(message: Message) -> None:  # noqa: C901
    if not isinstance(message, Message):
        _fail("Se esperaba un Message")
    if not isinstance(message.mti, str) or message.mti not in MTIS:
        _fail("MTI desconocido")
    if not isinstance(message.fields, dict):
        _fail("fields debe ser un dict")
    if any(not isinstance(field, int) or isinstance(field, bool) for field in message.fields):
        _fail("El número de campo debe ser un entero")
    for field, value in message.fields.items():
        if not isinstance(field, int) or isinstance(field, bool):
            _fail("El número de campo debe ser un entero")
        spec = PROFILE.get(field)
        if spec is None or message.mti not in spec.allowed:
            _fail("Campo no permitido por el perfil o MTI", field)
        _check_value(field, value, spec)
    for field, spec in PROFILE.items():
        if message.mti in spec.required and field not in message.fields:
            _fail("Falta un campo obligatorio", field)
    if message.mti in AUTH_RESPONSES:
        approved = message.fields.get(39) == "00"
        has_auth = 38 in message.fields
        if approved != has_auth:
            _fail("DE 38 debe aparecer si y solo si DE 39 es 00", 38)


def _set_bitmap(bitmap: bytearray, field: int) -> None:
    bit_index = field - 1
    bitmap[bit_index // 8] |= 1 << (7 - (bit_index % 8))


def _bitmap_bytes(bitmap: bytearray) -> bytes:
    return bytes(bitmap)


def encode(message: Message) -> bytes:
    """Codifica un mensaje lógico al formato de cable del perfil neutro v1."""
    _validate_fields(message)
    fields = message.fields
    primary = bytearray(8)
    secondary = bytearray(8)
    has_secondary = any(field > 64 for field in fields)
    if has_secondary:
        _set_bitmap(primary, 1)
    for field in fields:
        if field <= 64:
            _set_bitmap(primary, field)
        else:
            _set_bitmap(secondary, field - 64)
    chunks = [message.mti.encode("ascii"), _bitmap_bytes(primary)]
    if has_secondary:
        chunks.append(_bitmap_bytes(secondary))
    for field in sorted(fields):
        spec = PROFILE[field]
        value = fields[field].encode("ascii")
        if spec.variable == "LL":
            chunks.append(f"{len(value):02d}".encode("ascii"))
        elif spec.variable == "LLL":
            chunks.append(f"{len(value):03d}".encode("ascii"))
        chunks.append(value)
    return b"".join(chunks)


def _read_ascii(data: bytes, position: int, length: int, field: int | None) -> tuple[str, int]:
    end = position + length
    if end > len(data):
        _fail("Mensaje truncado", field)
    raw = data[position:end]
    try:
        return raw.decode("ascii"), end
    except UnicodeDecodeError:
        _fail("Byte no ASCII", field)


def _read_length(data: bytes, position: int, digits: int, field: int) -> tuple[int, int]:
    raw, end = _read_ascii(data, position, digits, field)
    if not raw.isdigit():
        _fail("Prefijo de longitud inválido", field)
    length = int(raw)
    if length == 0:
        _fail("El campo variable no puede estar vacío", field)
    return length, end


def _active_fields(bitmap: bytes, offset: int) -> list[int]:
    active: list[int] = []
    for index, byte in enumerate(bitmap):
        for bit in range(8):
            if byte & (1 << (7 - bit)):
                active.append(offset + index * 8 + bit + 1)
    return active


def decode(data: bytes) -> Message:  # noqa: C901, PLR0912
    """Decodifica bytes; toda entrada inválida se reporta como CodecError."""
    try:
        if not isinstance(data, bytes):
            _fail("La entrada debe ser bytes")
        if len(data) < 4:
            _fail("Mensaje truncado antes del MTI")
        mti_text, position = _read_ascii(data, 0, 4, None)
        if not mti_text.isdigit() or mti_text not in MTIS:
            _fail("MTI desconocido")
        if len(data) < position + 8:
            _fail("Bitmap primario truncado", 1)
        primary = data[position : position + 8]
        position += 8
        primary_active = _active_fields(primary, 0)
        has_secondary = 1 in primary_active
        active = [field for field in primary_active if field != 1]
        if has_secondary:
            if len(data) < position + 8:
                _fail("Bitmap secundario truncado", 1)
            secondary = data[position : position + 8]
            position += 8
            secondary_active = _active_fields(secondary, 64)
            if not secondary_active:
                _fail("Bit 1 activo sin campos secundarios", 1)
            active.extend(secondary_active)
        fields: dict[int, str] = {}
        for field in active:
            spec = PROFILE.get(field)
            if spec is None or mti_text not in spec.allowed:
                _fail("Bit activo para campo fuera del perfil o no permitido", field)
            if spec.variable is None:
                length = spec.length
            else:
                digits = 2 if spec.variable == "LL" else 3
                length, position = _read_length(data, position, digits, field)
                if length > spec.length:
                    _fail("Longitud variable supera el máximo", field)
            value, position = _read_ascii(data, position, length, field)
            _check_value(field, value, spec)
            fields[field] = value
        if position != len(data):
            _fail("Bytes sobrantes tras el último campo")
        message = Message(mti_text, fields)
        _validate_fields(message)
        return message
    except CodecError:
        raise
    except Exception as exc:
        raise CodecError("Entrada inválida para el perfil ISO 8583") from exc
