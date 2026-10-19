"""Catálogo de emisores sintéticos."""

from dataclasses import dataclass

SYNTHETIC_PREFIX = "999999"


@dataclass(frozen=True)
class Issuer:
    """Emisor sintético: código de 2 dígitos, país (ISO 3166-1 numérico), producto y esquema."""

    code: str
    country: str
    product: str
    scheme: str

    @property
    def prefix(self) -> str:
        """Prefijo de 8 dígitos del PAN: prefijo sintético más código de emisor."""
        return SYNTHETIC_PREFIX + self.code


ISSUERS: tuple[Issuer, ...] = (
    Issuer("00", "840", "debit", "alpha"),
    Issuer("01", "840", "credit", "beta"),
    Issuer("02", "484", "debit", "alpha"),
    Issuer("03", "484", "credit", "beta"),
)
