"""Project configuration (config.toml) and DuckDB connection helper."""

from __future__ import annotations

import os
import tomllib
from datetime import date
from functools import lru_cache
from pathlib import Path

import duckdb

# config.toml sits at the repo root (/home/src in containers).
CONFIG_PATH = Path(os.environ.get("NYC_TAXI_CONFIG", Path(__file__).resolve().parents[3] / "config.toml"))
REPO_ROOT = CONFIG_PATH.parent

PIPELINE_NAME = "nyc_taxi_etl"


@lru_cache(maxsize=1)
def load_config() -> dict:
    return tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def source_cfg(name: str) -> dict:
    return load_config()["sources"][name]


def repo_path(relative: str) -> Path:
    """Resolve a config path (relative to the repo root) to an absolute path."""
    return (REPO_ROOT / relative).resolve()


def duckdb_path() -> str:
    return os.environ.get("DUCKDB_PATH") or str(repo_path(load_config()["warehouse"]["path"]))


def connect(path: str | None = None, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open the shared warehouse with the same settings dbt uses (profiles.yml).

    Always use it as a context manager so the single-writer lock is released:
        with connect() as con: ...
    read_only=True takes a shared lock (other readers such as Power BI ODBC may
    stay open) and is used after the watermark step has closed the writer.
    """
    path = path or duckdb_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path("/tmp/duckdb_spill").mkdir(parents=True, exist_ok=True)
    return duckdb.connect(
        path,
        read_only=read_only,
        config={
            "memory_limit": os.environ.get("DUCKDB_MEMORY_LIMIT", "6GB"),
            "temp_directory": "/tmp/duckdb_spill",
            "preserve_insertion_order": False,
        },
    )


def month_range(start_year: int, end_year: int) -> list[date]:
    """First day of every month in [start_year, end_year]."""
    return [date(y, m, 1) for y in range(start_year, end_year + 1) for m in range(1, 13)]


def parse_month(text: str) -> date:
    """'2024-03' or '2024-03-01' -> date(2024, 3, 1)."""
    text = text.strip()
    return date(int(text[:4]), int(text[5:7]), 1)
