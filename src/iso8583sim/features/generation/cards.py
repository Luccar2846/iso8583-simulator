"""Pool determinista de tarjetas sintéticas con emisor y peso de actividad."""

import random
from dataclasses import dataclass

from iso8583sim.features.generation.errors import InvalidParameterError
from iso8583sim.features.generation.issuers import ISSUERS, Issuer
from iso8583sim.features.generation.pan import MAX_SEQUENCE, generate_pan

DEFAULT_POOL_SIZE = 3500
MAX_POOL_SIZE = 100_000
ACTIVITY_CAP = 100.0
SPEND_SIGMA = 0.6
SPEND_CAP = 10.0
ISSUER_WEIGHTS: tuple[tuple[str, int], ...] = (("00", 35), ("01", 25), ("02", 25), ("03", 15))

_PARETO_SHAPE = 1.5


@dataclass(frozen=True)
class Card:
    """Tarjeta sintética: PAN, emisor, peso de actividad (Pareto con tope) y perfil de gasto."""

    pan: str
    issuer: Issuer
    activity: float
    spend_factor: float


def _issuer_quotas(size: int) -> list[int]:
    """Cuota exacta por emisor: parte entera y restos por mayor resto (empate al menor índice)."""
    quotas = [size * weight // 100 for _, weight in ISSUER_WEIGHTS]
    remainders = [size * weight % 100 for _, weight in ISSUER_WEIGHTS]
    order = sorted(range(len(ISSUER_WEIGHTS)), key=lambda index: (-remainders[index], index))
    for index in order[: size - sum(quotas)]:
        quotas[index] += 1
    return quotas


def build_card_pool(seed: int, size: int = DEFAULT_POOL_SIZE) -> tuple[Card, ...]:
    """Construye el pool de ``size`` tarjetas, determinista según ``seed``."""
    if type(seed) is not int:
        raise InvalidParameterError("seed debe ser un int", parameter="seed")
    if type(size) is not int or not 1 <= size <= MAX_POOL_SIZE:
        raise InvalidParameterError(
            f"size debe ser un int entre 1 y {MAX_POOL_SIZE}", parameter="size"
        )
    issuers_by_code = {issuer.code: issuer for issuer in ISSUERS}
    rng = random.Random(seed)
    pairs: list[tuple[Issuer, int]] = []
    for (code, _), quota in zip(ISSUER_WEIGHTS, _issuer_quotas(size), strict=True):
        issuer = issuers_by_code[code]
        pairs.extend((issuer, sequence) for sequence in rng.sample(range(MAX_SEQUENCE + 1), quota))
    rng.shuffle(pairs)
    spend_rng = random.Random(f"spend:{seed}")
    return tuple(
        Card(
            pan=generate_pan(issuer, sequence),
            issuer=issuer,
            activity=min(rng.paretovariate(_PARETO_SHAPE), ACTIVITY_CAP),
            spend_factor=min(
                max(spend_rng.lognormvariate(0.0, SPEND_SIGMA), 1 / SPEND_CAP), SPEND_CAP
            ),
        )
        for issuer, sequence in pairs
    )
