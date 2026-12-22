"""``authorize_batch`` conserva los campos de ``BatchRecord`` que no decide (spec 028)."""

import dataclasses
from datetime import datetime

from iso8583sim.domain.accounts import build_accounts
from iso8583sim.domain.batch import BatchRecord
from iso8583sim.features.generation import build_card_pool
from iso8583sim.usecases import batch_authorization
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.batch_authorization import authorize_batch


@dataclasses.dataclass(frozen=True)
class _ExtendedRecord(BatchRecord):
    note: str = "sin nota"


def test_unknown_field_is_kept(monkeypatch) -> None:
    pool = build_card_pool(5)
    plain = generate_batch(5, 40, datetime(2026, 1, 1), 3, pool=pool)
    accounts = build_accounts(pool, 5, 40)
    expected = authorize_batch(plain, accounts)

    extended = tuple(
        _ExtendedRecord(
            transaction=record.transaction,
            request=record.request,
            response=record.response,
            request_wire=record.request_wire,
            response_wire=record.response_wire,
            note=f"nota {index}",
        )
        for index, record in enumerate(plain)
    )
    monkeypatch.setattr(batch_authorization, "BatchRecord", _ExtendedRecord)
    result = authorize_batch(extended, accounts)

    assert len(result) == len(expected) == 40
    for index, (got, want) in enumerate(zip(result, expected, strict=True)):
        assert type(got) is _ExtendedRecord
        assert got.note == f"nota {index}"
        assert got.transaction == want.transaction
        assert got.request == want.request
        assert got.response == want.response
        assert got.request_wire == want.request_wire
        assert got.response_wire == want.response_wire
    assert any(got.response != orig.response for got, orig in zip(result, plain, strict=True))
