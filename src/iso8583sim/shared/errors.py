"""Raíz común de los errores propios del simulador."""


class Iso8583SimError(Exception):
    """Base de todo error propio de ``iso8583sim``; un solo ``except`` los atrapa."""
