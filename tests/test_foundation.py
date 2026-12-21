import pytest
from src.config import Settings
from src import check

ENV = dict(SUPABASE_URL="https://demo.supabase.co/",
           SUPABASE_PUBLISHABLE_KEY="sb_publishable_example",
           GEMINI_API_KEY="fake_private_value")


@pytest.mark.parametrize("key", ENV)
def test_missing(key, capsys):
    assert check.run({**ENV, key: " "}) == 2
    assert key in capsys.readouterr().out


@pytest.mark.parametrize("override", [
    dict(SUPABASE_URL="https://demo.supabase.co.evil.example"),
    dict(SUPABASE_URL="http://demo.supabase.co"),
    dict(SUPABASE_PUBLISHABLE_KEY="sb_secret_example"),
])
def test_invalid(override):
    assert check.run({**ENV, **override}) == 2


def test_clients():
    settings = Settings.read(ENV)
    assert settings.url.endswith(".co")
    assert "fake_private_value" not in repr(settings)
    assert settings.database().auth
    with settings.ai() as ai:
        assert ai.models


def test_failure(monkeypatch, capsys):
    def fail(settings):
        raise RuntimeError(settings.gemini_key)

    monkeypatch.setattr(check, "supabase_check", fail)
    monkeypatch.setattr(check, "gemini_check", lambda _: True)
    assert check.run(ENV) == 1
    output = capsys.readouterr().out
    assert "fake_private_value" not in output
    assert "Gemini OK" in output
