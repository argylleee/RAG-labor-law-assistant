import pytest

from laborlaw.settings import groq_api_key


@pytest.fixture(autouse=True)
def empty_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


def test_no_key():
    assert groq_api_key() is None


def test_environment_wins_over_the_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("GROQ_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.setenv("GROQ_API_KEY", "from-environment")
    assert groq_api_key() == "from-environment"


@pytest.mark.parametrize(
    "text",
    [
        "GROQ_API_KEY=abc",
        '# note\nOTHER=1\nGROQ_API_KEY = "abc"\n',
        "export GROQ_API_KEY='abc'\r\n",
        "\ufeffGROQ_API_KEY=abc\n",  # Notepad and PowerShell can write a byte order mark
    ],
)
def test_reads_the_env_file(tmp_path, text):
    (tmp_path / ".env").write_text(text, encoding="utf-8")
    assert groq_api_key() == "abc"


@pytest.mark.parametrize("text", ["GROQ_API_KEY=\n", "# GROQ_API_KEY=abc\n"])
def test_empty_or_commented_key_is_no_key(tmp_path, text):
    (tmp_path / ".env").write_text(text, encoding="utf-8")
    assert groq_api_key() is None
