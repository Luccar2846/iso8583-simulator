"""Pruebas de ``build_accounts`` (spec 022): modelo propio del algoritmo, constantes y validación."""

import math
import random

import pytest

from iso8583sim.features.generation import (
    AMOUNT_SCALE,
    CURRENCY_BY_COUNTRY,
    MAX_BATCH_SIZE,
    Card,
    InvalidParameterError,
    build_card_pool,
)
from iso8583sim.usecases import batch_authorization as module
from iso8583sim.usecases.authorizer import Account
from iso8583sim.usecases.batch_authorization import build_accounts

POOL = build_card_pool(42)
SMALL = build_card_pool(7, 12)


def model(pool, seed, count):
    """Pasos 1 a 5 del contrato, escritos aparte, con los valores literales de la spec."""
    rng = random.Random(f"accounts:{seed}")
    total = sum(card.activity for card in pool)
    out = []
    for card in pool:
        currency = CURRENCY_BY_COUNTRY[card.issuer.country]
        scale = AMOUNT_SCALE[currency]
        status = rng.choices(["active", "blocked", "lost", "stolen"], cum_weights=[970, 985, 995, 1000])[0]
        ecom = rng.randrange(1000) < 900
        headroom = rng.lognormvariate(math.log(2.5), 0.5)
        expected = card.activity / total * count * 6000 * scale
        available = round(max(50000 * scale, expected) * headroom)
        limit = {"debit": 50000, "credit": 30000}[card.issuer.product] * scale
        out.append(Account(card.pan, status, currency, available, ecom, limit))
    return tuple(out)


@pytest.mark.parametrize(
    ("pool", "seed", "count"),
    [
        (POOL, 42, 1),
        (POOL, 42, 6000),
        (POOL, 7, 5000),
        (POOL, 7, 100000),
        (POOL, 0, 20000),
        (POOL, -3, 1),
        (SMALL, 1, 1),
        (SMALL, 1, 300),
        (SMALL, 99, 30),
    ],
)
def test_cuentas_iguales_al_modelo_propio(pool, seed, count):
    result = build_accounts(pool, seed, count)
    assert type(result) is tuple
    assert result == model(pool, seed, count)


def test_pool_de_una_tarjeta():
    pool = SMALL[:1]
    assert build_accounts(pool, 5, 10) == model(pool, 5, 10)


def test_el_pool_por_defecto_cubre_los_casos_de_escala_y_producto():
    accounts = build_accounts(POOL, 42, 1)
    seen = {
        (a.currency, card.issuer.product, a.atm_daily_limit)
        for a, card in zip(accounts, POOL, strict=True)
    }
    assert seen == {
        ("840", "debit", 50_000),
        ("840", "credit", 30_000),
        ("484", "debit", 900_000),
        ("484", "credit", 540_000),
    }
    assert {a.status for a in accounts} == {"active", "blocked", "lost", "stolen"}
    assert {a.ecom_enabled for a in accounts} == {True, False}


def test_una_cuenta_por_tarjeta_en_el_orden_del_pool():
    accounts = build_accounts(POOL, 42, 10)
    assert [a.pan for a in accounts] == [c.pan for c in POOL]
    assert all(type(a) is Account for a in accounts)


def test_la_cantidad_importa():
    busiest = max(range(len(POOL)), key=lambda i: POOL[i].activity)
    small = build_accounts(POOL, 42, 1)[busiest].available
    large = build_accounts(POOL, 42, 50000)[busiest].available
    assert large > small


def test_constantes_exactas():
    assert module.ACCOUNT_STATUS_WEIGHTS == (
        ("active", 970),
        ("blocked", 15),
        ("lost", 10),
        ("stolen", 5),
    )
    assert module.ECOM_ENABLED_PER_MIL == 900
    assert module.ATM_DAILY_LIMITS == {"debit": 50_000, "credit": 30_000}
    assert module.MIN_AVAILABLE == 50_000
    assert module.EXPECTED_TICKET == 6_000
    assert module.HEADROOM_MEDIAN == 2.5
    assert module.HEADROOM_SIGMA == 0.5


def test_determinismo_semilla_y_aislamiento_del_pool():
    pool = tuple(POOL)
    first = build_accounts(pool, 42, 100)
    assert build_accounts(pool, 42, 100) == first
    assert build_accounts(pool, 43, 100) != first
    assert pool == POOL


def test_no_consume_el_azar_global():
    random.seed(123)
    expected = random.random()
    random.seed(123)
    build_accounts(SMALL, 1, 10)
    assert random.random() == expected


def test_semilla_de_texto_independiente_del_pool():
    # Cambiar el pool no cambia el azar: el primer sorteo depende solo de la semilla.
    a = build_accounts(SMALL, 5, 10)
    b = build_accounts(SMALL[:3], 5, 10)
    assert [x.status for x in a[:3]] == [x.status for x in b]
    assert [x.ecom_enabled for x in a[:3]] == [x.ecom_enabled for x in b]


def bad(**kw):
    args = {"pool": SMALL, "seed": 1, "count": 10}
    args.update(kw)
    with pytest.raises(InvalidParameterError) as info:
        build_accounts(args["pool"], args["seed"], args["count"])
    return info.value.parameter


@pytest.mark.parametrize("pool", [list(SMALL), (), (SMALL[0], "x"), None, SMALL[0]])
def test_pool_invalido(pool):
    assert bad(pool=pool) == "pool"


class SubTuple(tuple):
    pass


def test_pool_subclase_de_tupla_invalida():
    assert bad(pool=SubTuple(SMALL)) == "pool"


def test_pool_con_subclase_de_card_invalida():
    class MyCard(Card):
        pass

    fake = MyCard(**{f: getattr(SMALL[0], f) for f in Card.__dataclass_fields__})
    assert bad(pool=(fake,)) == "pool"


@pytest.mark.parametrize("seed", [True, False, 1.0, "1", None])
def test_seed_invalida(seed):
    assert bad(seed=seed) == "seed"


@pytest.mark.parametrize("count", [True, 0, -1, MAX_BATCH_SIZE + 1, 1.0, "5", None])
def test_count_invalido(count):
    assert bad(count=count) == "count"


def test_bordes_validos_de_count():
    assert len(build_accounts(SMALL, 1, 1)) == len(SMALL)
    assert len(build_accounts(SMALL, 1, MAX_BATCH_SIZE)) == len(SMALL)


def test_gana_la_primera_fila_rota():
    assert bad(pool=[], seed="x") == "pool"
    assert bad(pool=[], count=0) == "pool"
    assert bad(seed="x", count=0) == "seed"
    assert bad(seed=True, count=True) == "seed"
