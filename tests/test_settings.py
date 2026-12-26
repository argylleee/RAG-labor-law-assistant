import pytest

from laborlaw.settings import gemini_api_key


@pytest.fixture(autouse=True)
def empty_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def test_no_key():
    assert gemini_api_key() is None


def test_environment_wins_over_the_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "from-environment")
    assert gemini_api_key() == "from-environment"


@pytest.mark.parametrize(
    "text",
    [
        "GEMINI_API_KEY=abc",
        '# note\nOTHER=1\nGEMINI_API_KEY = "abc"\n',
        "export GEMINI_API_KEY='abc'\r\n",
        "\ufeffGEMINI_API_KEY=abc\n",  # Notepad and PowerShell can write a byte order mark
    ],
)
def test_reads_the_env_file(tmp_path, text):
    (tmp_path / ".env").write_text(text, encoding="utf-8")
    assert gemini_api_key() == "abc"


@pytest.mark.parametrize("text", ["GEMINI_API_KEY=\n", "# GEMINI_API_KEY=abc\n"])
def test_empty_or_commented_key_is_no_key(tmp_path, text):
    (tmp_path / ".env").write_text(text, encoding="utf-8")
    assert gemini_api_key() is None
