"""Pruebas de ``iso8583sim lote --rafaga-por-mil`` (spec 030)."""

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
BASE = ["lote", "--semilla", "42", "--cantidad", "1500", "--inicio", "2026-03-01", "--dias", "1"]
NOT_FRAUD = {"fraud": False, "pattern": None}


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


def patterns(path):
    result = {}
    for line in lines(path):
        pattern = (line["label"] or {}).get("pattern")
        result[pattern] = result.get(pattern, 0) + 1
    return result


@pytest.mark.parametrize(
    ("options", "rates"),
    [
        (["--rafaga-por-mil", "40"], FraudRates(0, 40)),
        (["--rafaga-por-mil", "30", "--fraude-por-mil", "20"], FraudRates(20, 30)),
        (["--fraude-por-mil", "20"], FraudRates(20, 0)),
    ],
)
def test_without_autorizar_matches_use_case(tmp_path, capsys, options, rates) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out)] + options, capsys)[0] == 0
    expected = inject_fraud(generate_batch(42, 1500, START, 1), 42, rates)
    assert out.read_bytes() == reference(tmp_path, expected)


@pytest.mark.parametrize(
    ("options", "rates"),
    [
        (["--rafaga-por-mil", "40"], FraudRates(0, 40)),
        (["--rafaga-por-mil", "30", "--fraude-por-mil", "20"], FraudRates(20, 30)),
    ],
)
def test_with_autorizar_matches_use_case(tmp_path, capsys, options, rates) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--autorizar"] + options, capsys)[0] == 0
    expected = generate_authorized_batch(42, 1500, START, 1, rates)
    assert out.read_bytes() == reference(tmp_path, expected)


def test_option_alone_labels_and_counts(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--rafaga-por-mil", "40"], capsys)[0] == 0
    assert patterns(out) == {"burst": 60, None: 1440}
    assert all(line["label"] is not None for line in lines(out))


def test_both_options_count_each_pattern(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    args = BASE + ["--salida", str(out), "--rafaga-por-mil", "30", "--fraude-por-mil", "20"]
    assert run(args, capsys)[0] == 0
    assert patterns(out) == {"burst": 45, "atypical_amount": 30, None: 1425}


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
def test_rate_zero_alone_labels_all_not_fraud(tmp_path, capsys, extra) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--rafaga-por-mil", "0"] + extra, capsys)[0] == 0
    assert all(line["label"] == NOT_FRAUD for line in lines(out))


def test_without_any_option_label_is_null(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out)], capsys)[0] == 0
    assert all(line["label"] is None for line in lines(out))


def test_rates_are_passed_as_fifth_positional(tmp_path, capsys, monkeypatch) -> None:
    seen = []

    def fake(*args):
        seen.append(args)
        return generate_authorized_batch(*args)

    monkeypatch.setattr(cli, "generate_authorized_batch", fake)
    out = tmp_path / "l.jsonl"
    args = BASE + ["--salida", str(out), "--autorizar", "--rafaga-por-mil", "6"]
    assert run(args, capsys)[0] == 0
    assert seen == [(42, 1500, START, 1, FraudRates(0, 6))]


LOW = "una ráfaga necesita al menos 3 transacciones y la tasa da"
RANGE = "{} debe ser un int entre 0 y 100"


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
@pytest.mark.parametrize(
    ("count", "options", "message"),
    [
        ("1500", ["--rafaga-por-mil", "101"], RANGE.format("burst_per_mille")),
        ("1500", ["--rafaga-por-mil", "-1"], RANGE.format("burst_per_mille")),
        ("1500", ["--fraude-por-mil", "101"], RANGE.format("fraud_per_mille")),
        (
            "1500",
            ["--rafaga-por-mil", "51", "--fraude-por-mil", "50"],
            "fraud_per_mille y burst_per_mille no pueden sumar más de 100",
        ),
        ("1000", ["--rafaga-por-mil", "1"], f"{LOW} 1"),
        ("1000", ["--rafaga-por-mil", "2"], f"{LOW} 2"),
    ],
)
def test_errors_exit_2_without_file(tmp_path, capsys, extra, count, options, message) -> None:
    out = tmp_path / "l.jsonl"
    args = BASE + ["--salida", str(out)] + options + extra
    args[args.index("--cantidad") + 1] = count
    code, stdout, stderr = run(args, capsys)
    assert code == 2
    assert stdout == ""
    assert stderr == f"error: {message}\n"
    assert not out.exists()


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
def test_not_enough_close_purchases_exits_2(tmp_path, capsys, extra) -> None:
    out = tmp_path / "l.jsonl"
    args = [
        "lote", "--semilla", "3", "--cantidad", "200", "--inicio", "2026-03-01",
        "--dias", "31", "--salida", str(out), "--rafaga-por-mil", "100",
    ] + extra  # fmt: skip
    code, stdout, stderr = run(args, capsys)
    assert code == 2 and stdout == ""
    assert stderr.startswith("error: no hay compras bastante juntas para 20 fraudes en ráfaga (se armaron ")
    assert not out.exists()


def test_non_integer_value_is_usage_error(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--rafaga-por-mil", "x"], capsys)[0] == 2
    assert not out.exists()


def test_unknown_pattern_option_is_rejected(tmp_path, capsys) -> None:
    out = tmp_path / "l.jsonl"
    assert run(BASE + ["--salida", str(out), "--patron", "burst"], capsys)[0] == 2
    assert not out.exists()


@pytest.mark.parametrize("extra", [[], ["--autorizar"]])
def test_reversals_carry_card_amount_and_currency_of_their_original(
    tmp_path, capsys, extra
) -> None:
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    args = BASE + [
        "--salida", str(out), "--reversos-salida", str(rev), "--reversos-por-mil", "300",
        "--rafaga-por-mil", "100",
    ] + extra  # fmt: skip
    assert run(args, capsys)[0] == 0
    batch = lines(out)
    reversals = lines(rev)
    assert reversals
    on_burst = 0
    for reversal in reversals:
        original = batch[reversal["original_index"]]
        for field in ("2", "4", "49"):
            assert reversal["request"]["fields"][field] == original["request"]["fields"][field]
        on_burst += original["label"]["pattern"] == "burst"
    assert on_burst >= 1
