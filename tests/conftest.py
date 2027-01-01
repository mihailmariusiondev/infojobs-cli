"""Shared test setup."""
from pathlib import Path

import cli_session.pacing
import pytest
from cli_session import installed


@pytest.fixture(autouse=True)
def checkout_counts_as_installed(monkeypatch, tmp_path):
    """cli_session refuses live traffic outside a mise install; the suite never has any (sockets are disabled), so its checkout venv counts as one."""
    monkeypatch.setattr(installed, "INSTALLS", Path(installed.__file__).resolve().parent.parent)
    for kind in ("config", "state", "data"):  # the user's settings, cool-down and cookies are never read or written
        monkeypatch.setenv(f"XDG_{kind.upper()}_HOME", str(tmp_path / kind))
    monkeypatch.setenv("INFOJOBS_CHROME_PROFILE", str(tmp_path / "chrome"))
    monkeypatch.setattr(cli_session.pacing, "COUNTS", tmp_path / "counts")  # the shared count and its caps are the user's
    monkeypatch.setattr(cli_session.pacing, "CAPS", tmp_path / "caps.json")
