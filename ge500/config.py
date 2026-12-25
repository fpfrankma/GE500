"""Configuration from environment variables / .env. No secrets in code."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# v2 since 2026-10-18: identical data to v1 but averages keep their decimals.
DEFAULT_API_BASE = "https://prices.runescape.wiki/api/v2/osrs"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    database_url: str
    contact: str | None
    api_base: str = DEFAULT_API_BASE
    http_timeout: float = 30.0
    max_retries: int = 4
    backoff_base: float = 1.0
    pg_bin: str | None = None
    pg_data: str | None = None
    home: Path = field(default_factory=lambda: Path.home() / ".ge500")

    @property
    def user_agent(self) -> str:
        """User-Agent per wiki API policy: describe the app and give a contact."""
        from ge500 import __version__

        if not self.contact or self.contact.lower().endswith(("example.com", "example.org")):
            raise ConfigError(
                "GE500_CONTACT is not set, or still the example. The wiki prices API requires a descriptive "
                "User-Agent with a contact mechanism; set GE500_CONTACT in .env "
                "(email, Discord handle, or project URL) before ingesting."
            )
        return f"ge500-collector/{__version__} (OSRS GE market index research; {self.contact})"

    def require_database(self) -> str:
        if not self.database_url:
            raise ConfigError("GE500_DATABASE_URL is not set (see .env.example).")
        return self.database_url


def load_config(dotenv_path: Path | None = None) -> Config:
    load_dotenv(dotenv_path or PROJECT_ROOT / ".env")
    return Config(
        database_url=os.environ.get("GE500_DATABASE_URL", ""),
        contact=os.environ.get("GE500_CONTACT") or None,
        api_base=os.environ.get("GE500_API_BASE", DEFAULT_API_BASE),
        http_timeout=float(os.environ.get("GE500_HTTP_TIMEOUT", "30")),
        max_retries=int(os.environ.get("GE500_MAX_RETRIES", "4")),
        backoff_base=float(os.environ.get("GE500_BACKOFF_BASE", "1.0")),
        pg_bin=os.environ.get("GE500_PG_BIN") or None,
        pg_data=os.environ.get("GE500_PG_DATA") or None,
        home=Path(os.environ.get("GE500_HOME") or Path.home() / ".ge500").expanduser(),
    )
