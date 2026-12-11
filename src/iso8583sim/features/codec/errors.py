"""Errores del códec ISO 8583."""

from iso8583sim.shared import Iso8583SimError


class CodecError(Iso8583SimError, ValueError):
    """Error sintáctico; ``field`` identifica el DE causante si aplica."""

    def __init__(self, message: str, field: int | None = None) -> None:
        super().__init__(message)
        self.field = field
