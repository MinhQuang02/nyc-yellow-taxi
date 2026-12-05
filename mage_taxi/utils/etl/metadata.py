"""Operational metadata in schema etl (design doc §6, Bảng 37–39).

    etl.source_config – one row per source declared in config.toml
    etl.watermark     – last contiguous month loaded + tested
                        (advanced by orchestration.update_watermark only after
                        both dbt test passes succeed)
    etl.etl_run_log   – one row per (run_id, step_name, source_month)
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date, datetime
from typing import Iterator

import duckdb

from mage_taxi.utils.etl.settings import PIPELINE_NAME, load_config

# Step names written to etl.etl_run_log.step_name.
# load_staging / dbt_clean / dbt_dds / dbt_test come from the design doc (no
# export step: Power BI reads dds over ODBC). The zone sources get their own
# names because the log has no source column and (run_id, step_name,
# source_month) must stay unique. dbt_* and update_watermark: orchestration.py.
STEP_LOAD_STAGING = "load_staging"            # Yellow Taxi, one row per source_month
STEP_LOAD_ZONE_LOOKUP = "load_zone_lookup"    # Taxi Zone Lookup CSV (source_month NULL)
STEP_CHECK_SHAPEFILE = "check_zone_shapefile" # Taxi Zones Boundary (source_month NULL)

STATUSES = ("success", "failed", "skipped")

DDL = """
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS quarantine;
CREATE SCHEMA IF NOT EXISTS dds;
CREATE SCHEMA IF NOT EXISTS etl;

CREATE TABLE IF NOT EXISTS etl.source_config (
    source_name     VARCHAR  PRIMARY KEY,   -- yellow_trips, taxi_zone_lookup, taxi_zones_boundary
    source_type     VARCHAR  NOT NULL,      -- parquet | csv | shapefile
    path_pattern    VARCHAR  NOT NULL,      -- path / glob relative to repo root
    incremental_key VARCHAR,                -- source_month for yellow_trips, NULL = full load
    start_year      SMALLINT NOT NULL,
    end_year        SMALLINT NOT NULL,
    enabled         BOOLEAN  NOT NULL
);

CREATE TABLE IF NOT EXISTS etl.watermark (
    source_system     VARCHAR PRIMARY KEY,  -- = source_config.source_name (incremental sources)
    last_loaded_month DATE,                 -- last month of the contiguous loaded+tested+exported chain
    last_run_id       VARCHAR,
    updated_at        TIMESTAMP
);

CREATE TABLE IF NOT EXISTS etl.etl_run_log (
    run_id        VARCHAR   NOT NULL,
    pipeline_name VARCHAR   NOT NULL,
    step_name     VARCHAR   NOT NULL,
    source_month  DATE,                     -- NULL for run-wide steps
    started_at    TIMESTAMP NOT NULL,
    finished_at   TIMESTAMP,
    status        VARCHAR   NOT NULL,       -- success | failed | skipped
    rows_read     BIGINT,
    rows_loaded   BIGINT,
    rows_rejected BIGINT,
    error_message VARCHAR
);
"""


def ensure_metadata(con: duckdb.DuckDBPyConnection) -> None:
    """Create the warehouse schemas and etl tables if missing (idempotent)."""
    con.execute(DDL)


def sync_source_config(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Upsert every [sources.*] block of config.toml into etl.source_config."""
    rows = []
    for name, src in load_config()["sources"].items():
        row = {
            "source_name": name,
            "source_type": src["source_type"],
            "path_pattern": src["path_pattern"],
            "incremental_key": src.get("incremental_key") or None,
            "start_year": int(src["start_year"]),
            "end_year": int(src["end_year"]),
            "enabled": bool(src.get("enabled", True)),
        }
        con.execute(
            """
            INSERT INTO etl.source_config VALUES ($source_name, $source_type, $path_pattern,
                $incremental_key, $start_year, $end_year, $enabled)
            ON CONFLICT (source_name) DO UPDATE SET
                source_type = excluded.source_type, path_pattern = excluded.path_pattern,
                incremental_key = excluded.incremental_key, start_year = excluded.start_year,
                end_year = excluded.end_year, enabled = excluded.enabled
            """,
            row,
        )
        rows.append(row)
    return rows


def get_watermark(con: duckdb.DuckDBPyConnection, source_system: str) -> date | None:
    """Return last_loaded_month, creating an empty watermark row on first use."""
    con.execute(
        "INSERT INTO etl.watermark (source_system) VALUES (?) ON CONFLICT DO NOTHING",
        [source_system],
    )
    return con.execute(
        "SELECT last_loaded_month FROM etl.watermark WHERE source_system = ?", [source_system]
    ).fetchone()[0]


def new_run_id() -> str:
    """Sortable, unique run id, e.g. 20261205T153012_3f9a1c."""
    return f"{datetime.now():%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:6]}"


def write_log(
    con: duckdb.DuckDBPyConnection,
    *,
    run_id: str,
    step_name: str,
    source_month: date | None,
    started_at: datetime,
    status: str,
    rows_read: int | None = None,
    rows_loaded: int | None = None,
    rows_rejected: int | None = None,
    error_message: str | None = None,
    pipeline_name: str = PIPELINE_NAME,
) -> None:
    assert status in STATUSES, status
    # Re-running the same step of the same run replaces its log row.
    con.execute(
        """
        DELETE FROM etl.etl_run_log
        WHERE run_id = ? AND step_name = ? AND source_month IS NOT DISTINCT FROM ?
        """,
        [run_id, step_name, source_month],
    )
    con.execute(
        "INSERT INTO etl.etl_run_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [run_id, pipeline_name, step_name, source_month, started_at, datetime.now(), status,
         rows_read, rows_loaded, rows_rejected, (error_message or None) and error_message[:2000]],
    )


@contextmanager
def step_log(
    con: duckdb.DuckDBPyConnection, run_id: str, step_name: str, source_month: date | None = None
) -> Iterator[dict]:
    """Log one step. The body fills the yielded dict (status, rows_*, error_message).

    The body must COMMIT or ROLLBACK its own transaction; the log row is written
    afterwards in autocommit, so a failed step is still recorded as 'failed'.
    """
    started_at = datetime.now()
    info: dict = {"status": "success"}
    try:
        yield info
    except Exception as exc:
        write_log(con, run_id=run_id, step_name=step_name, source_month=source_month,
                  started_at=started_at, status="failed",
                  rows_read=info.get("rows_read"), rows_loaded=info.get("rows_loaded"),
                  rows_rejected=info.get("rows_rejected"),
                  error_message=f"{type(exc).__name__}: {exc}")
        raise
    write_log(con, run_id=run_id, step_name=step_name, source_month=source_month,
              started_at=started_at, status=info.get("status", "success"),
              rows_read=info.get("rows_read"), rows_loaded=info.get("rows_loaded"),
              rows_rejected=info.get("rows_rejected"), error_message=info.get("error_message"))
