"""`.env` loading: the file every key and setting is read from."""
from __future__ import annotations

from coldproof_sa.lib.weather_engine import load_dotenv


def test_a_blank_line_does_not_shadow_a_real_value(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("COLDPROOF_TEST_KEY_A=\n# comment\nCOLDPROOF_TEST_KEY_A=real-value\n")
    monkeypatch.delenv("COLDPROOF_TEST_KEY_A", raising=False)
    load_dotenv(env)
    import os
    assert os.environ["COLDPROOF_TEST_KEY_A"] == "real-value"
    monkeypatch.delenv("COLDPROOF_TEST_KEY_A")


def test_the_real_environment_wins_over_the_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('COLDPROOF_TEST_KEY_B="from-file"\n')
    monkeypatch.setenv("COLDPROOF_TEST_KEY_B", "from-shell")
    load_dotenv(env)
    import os
    assert os.environ["COLDPROOF_TEST_KEY_B"] == "from-shell"


def test_quotes_and_trailing_comments_are_stripped(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("COLDPROOF_TEST_KEY_C='abc def'\nCOLDPROOF_TEST_KEY_D=xyz # note\n")
    for k in ("COLDPROOF_TEST_KEY_C", "COLDPROOF_TEST_KEY_D"):
        monkeypatch.delenv(k, raising=False)
    load_dotenv(env)
    import os
    assert os.environ["COLDPROOF_TEST_KEY_C"] == "abc def"
    assert os.environ["COLDPROOF_TEST_KEY_D"] == "xyz"
    for k in ("COLDPROOF_TEST_KEY_C", "COLDPROOF_TEST_KEY_D"):
        monkeypatch.delenv(k)
