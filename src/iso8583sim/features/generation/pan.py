"""Generación y verificación de PAN sintéticos."""

from iso8583sim.features.generation.errors import InvalidParameterError
from iso8583sim.features.generation.issuers import ISSUERS, SYNTHETIC_PREFIX, Issuer

MAX_SEQUENCE = 9_999_999

_ASCII_DIGITS = frozenset("0123456789")


def _is_ascii_digits(value: object) -> bool:
    """True si ``value`` es un ``str`` no vacío de dígitos ASCII 0-9."""
    return isinstance(value, str) and len(value) > 0 and all(c in _ASCII_DIGITS for c in value)


def luhn_check_digit(body: str) -> str:
    """Calcula el dígito de control Luhn de ``body`` (dígitos ASCII)."""
    if not _is_ascii_digits(body):
        raise InvalidParameterError("body debe ser una cadena de dígitos ASCII", parameter="body")
    total = 0
    for position, char in enumerate(reversed(body)):
        digit = int(char)
        if position % 2 == 0:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return str((10 - total % 10) % 10)


def is_luhn_valid(pan: str) -> bool:
    """True si ``pan`` son dos o más dígitos ASCII con dígito Luhn correcto; nunca lanza."""
    if not _is_ascii_digits(pan) or len(pan) < 2:
        return False
    return pan[-1] == luhn_check_digit(pan[:-1])


def generate_pan(issuer: Issuer, sequence: int) -> str:
    """Genera un PAN sintético de 16 dígitos para ``issuer`` y ``sequence``."""
    if not isinstance(issuer, Issuer) or issuer not in ISSUERS:
        raise InvalidParameterError("issuer no pertenece al catálogo", parameter="issuer")
    if type(sequence) is not int or not 0 <= sequence <= MAX_SEQUENCE:
        raise InvalidParameterError(
            f"sequence debe ser un int entre 0 y {MAX_SEQUENCE}", parameter="sequence"
        )
    body = issuer.prefix + f"{sequence:07d}"
    return body + luhn_check_digit(body)


def is_synthetic_pan(pan: str) -> bool:
    """True si ``pan`` pertenece al espacio de PAN sintéticos; nunca lanza."""
    if not _is_ascii_digits(pan) or len(pan) != 16:
        return False
    if not pan.startswith(SYNTHETIC_PREFIX):
        return False
    if pan[6:8] not in {issuer.code for issuer in ISSUERS}:
        return False
    return is_luhn_valid(pan)
