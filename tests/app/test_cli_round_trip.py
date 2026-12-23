"""``lote`` cuando el códec falla al rehacer mensajes: código 4, el paso en stderr y nada escrito (spec 031)."""

import pytest

from iso8583sim.app import cli
from iso8583sim.features.codec import CodecError, Message
from iso8583sim.usecases import batch

BASE = ["lote", "--semilla", "42", "--cantidad", "400", "--inicio", "2026-03-01"]


def run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _fail_after_generation(monkeypatch: pytest.MonkeyPatch, mode: str, mti: str) -> None:
    """Rompe ``mti`` en ``encode`` o ``decode`` una vez que ``generate_batch`` terminó."""
    real_generate = batch.generate_batch
    state = {"armed": False}
    real_encode, real_decode = batch.encode, batch.decode

    def generate(*args, **kwargs):
        result = real_generate(*args, **kwargs)
        state["armed"] = True
        return result

    def fake_encode(message: Message) -> bytes:
        if state["armed"] and mode == "encode" and message.mti == mti:
            raise CodecError("falla simulada")
        return real_encode(message)

    def fake_decode(data: bytes) -> Message:
        message = real_decode(data)
        if state["armed"] and mode == "decode" and message.mti == mti:
            return Message(message.mti, {})
        return message

    monkeypatch.setattr(cli, "generate_batch", generate)
    monkeypatch.setattr("iso8583sim.usecases.batch_authorization.generate_batch", generate)
    monkeypatch.setattr(batch, "encode", fake_encode)
    monkeypatch.setattr(batch, "decode", fake_decode)


def _assert_exit_4(tmp_path, capsys, extra, stage: str) -> None:
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    argv = [*BASE, "--salida", str(out), *extra]
    code, stdout, stderr = run(argv, capsys)
    assert code == 4
    assert stdout == ""
    assert len(stderr.splitlines()) == 1
    assert "registros no hicieron la ida y vuelta" in stderr
    assert stderr.strip().endswith(f"; paso: {stage}")
    assert sorted(p.name for p in tmp_path.iterdir()) == []
    assert not out.exists() and not rev.exists()


@pytest.mark.parametrize("mode", ["encode", "decode"])
def test_fraud_failure_exits_4(tmp_path, capsys, monkeypatch, mode) -> None:
    _fail_after_generation(monkeypatch, mode, "0210")
    _assert_exit_4(tmp_path, capsys, ["--fraude-por-mil", "50"], "fraude")


@pytest.mark.parametrize("mode", ["encode", "decode"])
def test_burst_failure_exits_4(tmp_path, capsys, monkeypatch, mode) -> None:
    _fail_after_generation(monkeypatch, mode, "0200")
    _assert_exit_4(tmp_path, capsys, ["--rafaga-por-mil", "30"], "fraude")


@pytest.mark.parametrize("mode", ["encode", "decode"])
def test_authorization_failure_exits_4(tmp_path, capsys, monkeypatch, mode) -> None:
    _fail_after_generation(monkeypatch, mode, "0210")
    _assert_exit_4(tmp_path, capsys, ["--autorizar"], "autorización")


def test_all_three_options_fail_in_the_fraud_step_first(tmp_path, capsys, monkeypatch) -> None:
    _fail_after_generation(monkeypatch, "encode", "0200")
    rev = tmp_path / "r.jsonl"
    extra = ["--autorizar", "--fraude-por-mil", "30", "--rafaga-por-mil", "30",
             "--reversos-salida", str(rev), "--reversos-por-mil", "100"]
    _assert_exit_4(tmp_path, capsys, extra, "fraude")


def test_authorization_with_fraud_options_fails_in_authorization(tmp_path, capsys, monkeypatch) -> None:
    # solo el 0210 que crea el autorizador falla: el fraude, que rehace 0200 y 0210, pasa antes
    real_encode = batch.encode
    real_generate = batch.generate_batch
    from iso8583sim.usecases import batch_authorization

    state = {"fraud_done": False}

    def generate(*args, **kwargs):
        return real_generate(*args, **kwargs)

    def authorize(records, accounts):
        state["fraud_done"] = True
        return real_authorize(records, accounts)

    real_authorize = batch_authorization.authorize_batch

    def fake_encode(message: Message) -> bytes:
        if state["fraud_done"] and message.mti == "0210":
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(batch_authorization, "authorize_batch", authorize)
    monkeypatch.setattr(batch, "encode", fake_encode)
    rev = tmp_path / "r.jsonl"
    extra = ["--autorizar", "--fraude-por-mil", "30", "--rafaga-por-mil", "30",
             "--reversos-salida", str(rev), "--reversos-por-mil", "100"]
    _assert_exit_4(tmp_path, capsys, extra, "autorización")


def test_reversals_only_failure_exits_4_without_any_file(tmp_path, capsys, monkeypatch) -> None:
    real_encode = batch.encode

    def fake_encode(message: Message) -> bytes:
        if message.mti == "0400":
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(batch, "encode", fake_encode)
    rev = tmp_path / "r.jsonl"
    extra = ["--reversos-salida", str(rev), "--reversos-por-mil", "100"]
    _assert_exit_4(tmp_path, capsys, extra, "reversos")
