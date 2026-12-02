"""Configuration comes from the environment, with portable defaults."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from ge500 import jobs
from ge500.config import Config, load_config


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for key in ("GE500_HOME", "GE500_DATABASE_URL", "GE500_CONTACT", "GE500_PG_BIN",
                "GE500_PG_DATA"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path / "no.env"   # a dotenv path that does not exist


def test_home_defaults_to_dot_ge500_under_the_user_home(clean_env):
    assert load_config(clean_env).home == Path.home() / ".ge500"


def test_home_expands_a_tilde(clean_env, monkeypatch):
    monkeypatch.setenv("GE500_HOME", "~/ge500-data")
    assert load_config(clean_env).home == Path.home() / "ge500-data"


def test_ensure_postgres_calls_the_platform_pg_ctl(monkeypatch, tmp_path):
    calls = []
    reachable = iter([False, True])
    monkeypatch.setattr(jobs, "_port_open", lambda host, port: next(reachable))
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    config = Config(database_url="postgresql://u:p@localhost:5432/db", contact=None,
                    pg_bin=str(tmp_path / "bin"), pg_data=str(tmp_path / "data"),
                    home=tmp_path / "home")
    jobs.ensure_postgres(config, wait_seconds=1)
    exe = Path(calls[0][0]).name
    assert exe == ("pg_ctl.exe" if sys.platform == "win32" else "pg_ctl")
    assert calls[0][1:4] == ["start", "-D", str(tmp_path / "data")]
