"""Pruebas de ``iso8583sim lote --fraude-por-mil`` (spec 029)."""

import json
from datetime import datetime

import pytest

from iso8583sim.app import cli
from iso8583sim.domain.fraud import FraudRates
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.batch_authorization import generate_authorized_batch
from iso8583sim.usecases.export import export_batch_jsonl
from iso8583sim.usecases.fraud import inject_fraud

START = datetime(2026, 3, 1)
BASE = ["lote", "--semilla", "42", "--cantidad", "1500", "--inicio", "2026-03-01"]


def run(argv, capsys):
    try:
        code = cli.main(argv)
    except SystemExit as exc:
        code = exc.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def reference(tmp_path, records) -> bytes:
    export_batch_jsonl(tmp_path / "ref.jsonl", records)
    return (tmp_path / "ref.jsonl").read_bytes()


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_without_option_label_is_null(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out)], capsys)[0] == 0
    assert all(line["label"] is None for line in lines(out))


def test_without_autorizar_matches_use_case(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--fraude-por-mil", "40"], capsys)[0] == 0
    expected = inject_fraud(generate_batch(42, 1500, START), 42, FraudRates(40))
    assert out.read_bytes() == reference(tmp_path, expected)
    assert sum(line["label"]["fraud"] for line in lines(out)) == 60


def test_with_autorizar_matches_use_case(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    args = BASE + ["--salida", str(out), "--fraude-por-mil", "40", "--autorizar"]
    assert run(args, capsys)[0] == 0
    expected = generate_authorized_batch(42, 1500, START, 7, FraudRates(40))
    assert out.read_bytes() == reference(tmp_path, expected)


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
def test_rate_zero_labels_all_not_fraud(tmp_path, capsys, extra) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--fraude-por-mil", "0"] + extra, capsys)[0] == 0
    assert all(line["label"] == {"fraud": False, "pattern": None} for line in lines(out))


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
@pytest.mark.parametrize("value", ["101", "-1"])
def test_out_of_range_exits_2_without_file(tmp_path, capsys, extra, value) -> None:
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(
        BASE + ["--salida", str(out), "--fraude-por-mil", value] + extra, capsys
    )
    assert code == 2
    assert stdout == ""
    assert stderr == "error: fraud_per_mille debe ser un int entre 0 y 100\n"
    assert not out.exists()


def test_non_integer_value_is_usage_error(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--fraude-por-mil", "x"], capsys)[0] == 2
    assert not out.exists()


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
def test_reversals_come_from_the_changed_batch(tmp_path, capsys, extra) -> None:
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    args = BASE + [
        "--salida", str(out), "--reversos-salida", str(rev), "--reversos-por-mil", "100",
        "--fraude-por-mil", "100",
    ] + extra  # fmt: skip
    assert run(args, capsys)[0] == 0
    batch = lines(out)
    reversals = lines(rev)
    assert reversals
    assert all(line["label"] is None for line in reversals)
    fraud_amounts = 0
    for reversal in reversals:
        original = batch[reversal["original_index"]]
        assert reversal["request"]["fields"]["4"] == original["request"]["fields"]["4"]
        fraud_amounts += original["label"]["fraud"]
    assert fraud_amounts >= 1


def test_option_is_passed_as_fifth_positional(tmp_path, capsys, monkeypatch) -> None:
    seen = []

    def fake(*args):
        seen.append(args)
        return generate_authorized_batch(*args)

    monkeypatch.setattr(cli, "generate_authorized_batch", fake)
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--autorizar", "--fraude-por-mil", "5"], capsys)[0] == 0
    assert seen == [(42, 1500, START, 7, FraudRates(5))]
