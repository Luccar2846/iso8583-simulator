"""Errores de la feature de generación."""

from iso8583sim.shared import Iso8583SimError


class InvalidParameterError(Iso8583SimError, ValueError):
    """Parámetro inválido; ``parameter`` es el nombre del parámetro causante si aplica."""

    def __init__(self, message: str, parameter: str | None = None) -> None:
        super().__init__(message)
        self.parameter = parameter
