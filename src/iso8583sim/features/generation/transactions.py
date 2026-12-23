"""Generador determinista de transacciones sintéticas (autorizaciones tipadas, sin mensaje ISO 8583)."""

import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import accumulate

from iso8583sim.features.generation.acceptors import ACCEPTORS, Acceptor, Channel
from iso8583sim.features.generation.cards import SPEND_SIGMA, Card
from iso8583sim.features.generation.errors import InvalidParameterError

MAX_BATCH_SIZE = 100_000
MAX_WINDOW_DAYS = 31
WINDOW_LIMIT = datetime(9999, 12, 31)
MIN_AMOUNT = 500
MAX_AMOUNT = 1_000_000

CHANNEL_WEIGHTS: tuple[tuple[Channel, int], ...] = (
    (Channel.POS, 70),
    (Channel.ATM, 10),
    (Channel.ECOM, 20),
)
HOUR_WEIGHTS: tuple[int, ...] = (
    1, 1, 1, 1, 1, 2, 4, 8, 12, 14, 15, 16, 18, 16, 14, 14, 15, 16, 16, 14, 10, 6, 3, 2,
)  # fmt: skip
RESPONSE_WEIGHTS: tuple[tuple[str, int], ...] = (
    ("00", 940),
    ("51", 30),
    ("05", 12),
    ("91", 8),
    ("55", 5),
    ("61", 2),
    ("96", 3),
)
CURRENCY_BY_COUNTRY: dict[str, str] = {"840": "840", "484": "484"}
AMOUNT_SCALE: dict[str, int] = {"840": 1, "484": 18}
# POS_SIGMA y ECOM_SIGMA son la dispersión total (ln) de los montos del canal entre todas las tarjetas.
# Cada monto se sortea con sqrt(sigma**2 - SPEND_SIGMA**2) alrededor de mediana × perfil de la tarjeta.
POS_MEDIAN = 3000
POS_SIGMA = 1.0
ECOM_MEDIAN = 4500
ECOM_SIGMA = 1.2
ATM_AMOUNTS: dict[str, tuple[int, ...]] = {
    "840": (2000, 4000, 6000, 10000, 20000),
    "484": (20000, 50000, 100000, 200000, 300000),
}
ATM_AMOUNT_WEIGHTS: tuple[int, ...] = (20, 25, 15, 30, 10)
POS_ENTRY_MODES: tuple[tuple[str, int], ...] = (("051", 70), ("071", 25), ("021", 5))
PROCESSING_CODE: dict[Channel, str] = {
    Channel.POS: "000000",
    Channel.ATM: "010000",
    Channel.ECOM: "000000",
}
CONDITION_CODE: dict[Channel, str] = {Channel.POS: "00", Channel.ATM: "00", Channel.ECOM: "59"}

_ENTRY_MODE = {Channel.ATM: "051", Channel.ECOM: "010"}
_LOGNORMAL = {
    Channel.POS: (POS_MEDIAN, POS_SIGMA),
    Channel.ECOM: (ECOM_MEDIAN, ECOM_SIGMA),
}


def max_amount(currency: str) -> int:
    """Tope del monto de una compra en la moneda dada: ``MAX_AMOUNT * AMOUNT_SCALE[currency]``."""
    return MAX_AMOUNT * AMOUNT_SCALE[currency]


def usual_amount(card: Card, channel: Channel) -> float:
    """Monto habitual de la tarjeta en el canal: mediana × escala de su moneda × ``spend_factor``.

    ATM no tiene mediana: lanza ``KeyError``.
    """
    median, _ = _LOGNORMAL[channel]
    currency = CURRENCY_BY_COUNTRY[card.issuer.country]
    return median * AMOUNT_SCALE[currency] * card.spend_factor


def draw_amount(rng: random.Random, card: Card, channel: Channel) -> int:
    """Sortea el monto de una compra POS o ECOM de la tarjeta, con un solo sorteo lognormal.

    La mediana es ``usual_amount(card, channel)`` y la dispersión, la del canal sin la del perfil
    de gasto. Se redondea y se acota entre ``MIN_AMOUNT`` y el tope de la moneda de la tarjeta.
    ATM no tiene mediana: lanza ``KeyError``.
    """
    _, sigma = _LOGNORMAL[channel]
    mu = math.log(usual_amount(card, channel))
    within = math.sqrt(sigma**2 - SPEND_SIGMA**2)
    currency = CURRENCY_BY_COUNTRY[card.issuer.country]
    return min(max(round(rng.lognormvariate(mu, within)), MIN_AMOUNT), max_amount(currency))


_ACCEPTORS_BY_CHANNEL: dict[Channel, tuple[Acceptor, ...]] = {
    channel: tuple(a for a in ACCEPTORS if a.channel is channel) for channel, _ in CHANNEL_WEIGHTS
}


@dataclass(frozen=True)
class Transaction:
    """Autorización sintética: petición y respuesta, con los campos que usará el mensaje."""

    timestamp: datetime
    card: Card
    acceptor: Acceptor
    amount: int
    currency: str
    processing_code: str
    pos_entry_mode: str
    pos_condition_code: str
    stan: str
    rrn: str
    response_code: str
    auth_code: str | None


def _validate(pool: object, seed: object, count: object, start: object, days: object) -> None:
    """Valida los parámetros en orden; el primero inválido gana."""
    if (
        type(pool) is not tuple
        or not pool
        or any(type(card) is not Card for card in pool)
    ):
        raise InvalidParameterError("pool debe ser una tupla no vacía de Card", parameter="pool")
    if type(seed) is not int:
        raise InvalidParameterError("seed debe ser un int", parameter="seed")
    if type(count) is not int or not 1 <= count <= MAX_BATCH_SIZE:
        raise InvalidParameterError(
            f"count debe ser un int entre 1 y {MAX_BATCH_SIZE}", parameter="count"
        )
    if (
        type(start) is not datetime
        or start.tzinfo is not None
        or (start.hour, start.minute, start.second, start.microsecond) != (0, 0, 0, 0)
    ):
        raise InvalidParameterError(
            "start debe ser un datetime sin zona horaria a las 00:00:00", parameter="start"
        )
    if type(days) is not int or not 1 <= days <= MAX_WINDOW_DAYS:
        raise InvalidParameterError(
            f"days debe ser un int entre 1 y {MAX_WINDOW_DAYS}", parameter="days"
        )
    if (WINDOW_LIMIT - start).days < days:
        raise InvalidParameterError(
            "la ventana debe terminar a más tardar el 9999-12-30", parameter="days"
        )


def generate_transactions(
    pool: tuple[Card, ...],
    seed: int,
    count: int,
    start: datetime,
    days: int = 7,
) -> tuple[Transaction, ...]:
    """Genera ``count`` transacciones ordenadas por hora, deterministas según ``seed``.

    La hora es UTC sin zona dentro de ``[start, start + days)``. Los parámetros de realismo
    son hipótesis de modelado, no datos reales.
    """
    _validate(pool, seed, count, start, days)
    rng = random.Random(seed)

    card_cum = list(accumulate(card.activity for card in pool))
    hour_cum = list(accumulate(HOUR_WEIGHTS))
    channels = [channel for channel, _ in CHANNEL_WEIGHTS]
    channel_cum = list(accumulate(weight for _, weight in CHANNEL_WEIGHTS))
    response_codes = [code for code, _ in RESPONSE_WEIGHTS]
    response_cum = list(accumulate(weight for _, weight in RESPONSE_WEIGHTS))
    entry_modes = [mode for mode, _ in POS_ENTRY_MODES]
    entry_cum = list(accumulate(weight for _, weight in POS_ENTRY_MODES))
    atm_cum = list(accumulate(ATM_AMOUNT_WEIGHTS))

    drafts = []
    for _ in range(count):
        day = rng.randrange(days)
        hour = rng.choices(range(24), cum_weights=hour_cum)[0]
        timestamp = start + timedelta(
            days=day, hours=hour, minutes=rng.randrange(60), seconds=rng.randrange(60)
        )
        card = rng.choices(pool, cum_weights=card_cum)[0]
        channel = rng.choices(channels, cum_weights=channel_cum)[0]
        acceptor = rng.choice(_ACCEPTORS_BY_CHANNEL[channel])
        currency = CURRENCY_BY_COUNTRY[card.issuer.country]
        if channel is Channel.POS:
            entry_mode = rng.choices(entry_modes, cum_weights=entry_cum)[0]
        else:
            entry_mode = _ENTRY_MODE[channel]
        if channel is Channel.ATM:
            amount = rng.choices(ATM_AMOUNTS[currency], cum_weights=atm_cum)[0]
        else:
            amount = draw_amount(rng, card, channel)
        response = rng.choices(response_codes, cum_weights=response_cum)[0]
        auth_code = f"{rng.randrange(10**6):06d}" if response == "00" else None
        drafts.append(
            (timestamp, card, acceptor, amount, currency, entry_mode, response, auth_code)
        )

    drafts.sort(key=lambda draft: draft[0])

    transactions = []
    for index, (timestamp, card, acceptor, amount, currency, entry_mode, response, auth_code) in (
        enumerate(drafts)
    ):
        stan = f"{index % 999_999 + 1:06d}"
        day_of_year = timestamp.timetuple().tm_yday
        rrn = f"{timestamp.year % 10}{day_of_year:03d}{timestamp.hour:02d}{stan}"
        transactions.append(
            Transaction(
                timestamp=timestamp,
                card=card,
                acceptor=acceptor,
                amount=amount,
                currency=currency,
                processing_code=PROCESSING_CODE[acceptor.channel],
                pos_entry_mode=entry_mode,
                pos_condition_code=CONDITION_CODE[acceptor.channel],
                stan=stan,
                rrn=rrn,
                response_code=response,
                auth_code=auth_code,
            )
        )
    return tuple(transactions)
