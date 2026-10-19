"""Mensajes lógicos del perfil neutro ISO 8583."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Message:
    """Mensaje ISO 8583: MTI y campos presentes, sin prefijos LL/LLL."""

    mti: str
    fields: dict[int, str]
