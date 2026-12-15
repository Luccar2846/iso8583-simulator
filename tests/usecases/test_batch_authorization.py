"""Pruebas de ``authorize_batch`` (spec 022): modelo propio de las reglas, coherencia y estado."""

import dataclasses
from datetime import datetime

import pytest

from iso8583sim.features.codec import encode
from iso8583sim.features.generation import InvalidParameterError, build_card_pool
from iso8583sim.domain.authorizer import Account, InvalidAccountError, InvalidRequestError
from iso8583sim.domain.batch import BatchRecord, transaction_to_messages
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.domain.accounts import build_accounts
from iso8583sim.usecases.batch_authorization import authorize_batch

START = datetime(2026, 1, 1)
POOL = build_card_pool(42)


def decide_model(records, accounts):
    """Reglas de la 018 con estado, escritas aparte; devuelve [(DE 39, DE 38 o None)]."""
    by_pan = {a.pan: a for a in accounts}
    avail = {a.pan: a.available for a in accounts}
    atm = {}
    approvals = 0
    out = []
    for rec in records:
        f = rec.request.fields
        acc = by_pan.get(f[2])
        code = "00"
        amount = int(f[4])
        kind = f[3][:2]
        if acc is None:
            code = "14"
        elif acc.status == "lost":
            code = "41"
        elif acc.status == "stolen":
            code = "43"
        elif acc.status == "blocked":
            code = "62"
        elif kind not in ("00", "01"):
            code = "12"
        elif amount == 0:
            code = "13"
        elif f[49] != acc.currency:
            code = "57"
        elif f[25] == "59" and not acc.ecom_enabled:
            code = "57"
        elif kind == "01" and atm.get((acc.pan, f[13]), 0) + amount > acc.atm_daily_limit:
            code = "61"
        elif amount > avail[acc.pan]:
            code = "51"
        if code == "00":
            avail[acc.pan] -= amount
            if kind == "01":
                atm[(acc.pan, f[13])] = atm.get((acc.pan, f[13]), 0) + amount
            approvals += 1
            out.append((code, f"{approvals:06d}"))
        else:
            out.append((code, None))
    return out


@pytest.fixture(scope="module")
def batch():
    return generate_batch(42, 400, START, 7, POOL)


def tight_accounts(batch):
    """Cuentas a mano con saldos y límites chicos para forzar 00, 51 y 61 (magnitudes distintas)."""
    pans = sorted({r.request.fields[2] for r in batch})
    accounts = []
    for i, pan in enumerate(pans):
        currency = next(r.request.fields[49] for r in batch if r.request.fields[2] == pan)
        accounts.append(
            Account(pan, "active", currency, 3000 + 7000 * (i % 5), i % 3 != 0, 2000 + 1500 * (i % 4))
        )
    return tuple(accounts)


def assert_decisions(records, accounts):
    result = authorize_batch(records, accounts)
    expected = decide_model(records, accounts)
    assert len(result) == len(records)
    got = [(r.response.fields[39], r.response.fields.get(38)) for r in result]
    assert got == expected
    return result, {code for code, _ in expected}


def test_decision_con_cuentas_de_build_accounts(batch):
    accounts = build_accounts(POOL, 42, 400)
    _, codes = assert_decisions(batch, accounts)
    assert "00" in codes


def test_decision_con_cuentas_chicas_aparecen_00_51_y_61(batch):
    accounts = tight_accounts(batch)
    _, codes = assert_decisions(batch, accounts)
    assert {"00", "51", "61"} <= codes


def test_decision_otros_codigos_con_estados(batch):
    pans = sorted({r.request.fields[2] for r in batch})
    statuses = ["active", "blocked", "lost", "stolen"]
    accounts = tuple(
        Account(
            pan,
            statuses[i % 4],
            "840" if i % 7 else "978",
            10**12,
            i % 2 == 0,
            10**12,
        )
        for i, pan in enumerate(pans[:-3])
    )
    _, codes = assert_decisions(batch, accounts)
    assert {"14", "41", "43", "62", "57", "00"} <= codes


def test_coherencia_del_registro(batch):
    accounts = tight_accounts(batch)
    originals = tuple(batch)
    result = authorize_batch(batch, accounts)
    assert batch == originals
    changed_code = False
    for old, new in zip(batch, result, strict=True):
        t = new.transaction
        assert t.response_code == new.response.fields[39]
        assert t.auth_code == new.response.fields.get(38)
        assert new.response_wire == encode(new.response)
        assert new.request == old.request
        assert new.request_wire == old.request_wire
        rest_old = dataclasses.replace(old.transaction, response_code="", auth_code=None)
        rest_new = dataclasses.replace(t, response_code="", auth_code=None)
        assert rest_old == rest_new
        assert transaction_to_messages(t)[1] == new.response
        assert type(new) is BatchRecord
        if old.transaction.response_code == "00" and t.response_code != "00":
            changed_code = True
            assert t.auth_code is None
            assert new.response_wire != old.response_wire
            assert 38 not in new.response.fields
    assert changed_code


def test_auth_code_none_cuando_no_aprueba(batch):
    result = authorize_batch(batch, ())
    assert all(r.transaction.response_code == "14" for r in result)
    assert all(r.transaction.auth_code is None for r in result)
    assert all(38 not in r.response.fields for r in result)


def first_purchase(batch):
    return next(r for r in batch if r.request.fields[3][:2] == "00" and r.request.fields[25] != "59")


def test_memoria_entre_registros_mismo_pan(batch):
    rec = first_purchase(batch)
    amount = int(rec.request.fields[4])
    account = Account(rec.request.fields[2], "active", rec.request.fields[49], amount, True, 10**9)
    result = authorize_batch((rec, rec), (account,))
    assert [r.response.fields[39] for r in result] == ["00", "51"]
    assert result[0].response.fields[38] == "000001"
    assert 38 not in result[1].response.fields


def test_dos_llamadas_iguales_dan_lo_mismo(batch):
    accounts = tight_accounts(batch)
    first = authorize_batch(batch, accounts)
    second = authorize_batch(batch, accounts)
    assert first == second
    approved = [r for r in first if r.response.fields[39] == "00"]
    assert approved[0].response.fields[38] == "000001"


def test_codigos_de_autorizacion_consecutivos(batch):
    result = authorize_batch(batch, tight_accounts(batch))
    codes = [r.response.fields[38] for r in result if 38 in r.response.fields]
    assert codes == [f"{i:06d}" for i in range(1, len(codes) + 1)]


def bad_records(records, accounts):
    with pytest.raises(InvalidParameterError) as info:
        authorize_batch(records, accounts)
    assert info.value.parameter == "records"


def test_records_invalidos(batch):
    bad_records(list(batch), ())
    bad_records((), ())
    bad_records((batch[0], "x"), ())
    bad_records(None, ())


def test_records_gana_sobre_accounts_invalidas(batch):
    bad_records((), [1])
    bad_records(list(batch), "no")


def test_accounts_invalidas_con_records_validos(batch):
    with pytest.raises(InvalidAccountError):
        authorize_batch(batch[:2], [])
    with pytest.raises(InvalidAccountError):
        authorize_batch(batch[:2], ("x",))


def test_peticion_invalida_se_propaga(batch):
    rec = batch[0]
    broken = dataclasses.replace(rec, request=dataclasses.replace(rec.request, mti="0100"))
    with pytest.raises(InvalidRequestError):
        authorize_batch((rec, broken), ())
