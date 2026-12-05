"""Source -> Staging loads (tasks 1.2, 1.3).

staging.stg_yellow_trips      raw Yellow Taxi rows + batch metadata (Bảng 33)
staging.stg_taxi_zone_lookup  raw Taxi Zone Lookup CSV + metadata (Bảng 36)
Taxi Zones shapefile          validated in place (data/raw/taxi_zones), read by dbt via ST_Read

Values are kept exactly as in the source. Only two things happen here:
  * column names are aligned to one schema (Airport_fee -> airport_fee, R01)
  * a column missing from older files is added as NULL (cbd_congestion_fee in 2024, R01)
Cleaning / rejecting is done later by dbt (stg_yellow_trips_clean, quarantine).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import duckdb

from mage_taxi.utils.etl.metadata import (
    STEP_CHECK_SHAPEFILE,
    STEP_LOAD_STAGING,
    STEP_LOAD_ZONE_LOOKUP,
    get_watermark,
    step_log,
)
from mage_taxi.utils.etl.settings import month_range, parse_month, repo_path, source_cfg

# --------------------------------------------------------------------------
# staging.stg_yellow_trips
# (target column, DuckDB type, accepted source names – matched case-insensitively)
# --------------------------------------------------------------------------
YELLOW_COLUMNS: list[tuple[str, str, tuple[str, ...]]] = [
    ("VendorID", "INTEGER", ("VendorID",)),
    ("tpep_pickup_datetime", "TIMESTAMP", ("tpep_pickup_datetime",)),
    ("tpep_dropoff_datetime", "TIMESTAMP", ("tpep_dropoff_datetime",)),
    ("passenger_count", "BIGINT", ("passenger_count",)),
    ("trip_distance", "DOUBLE", ("trip_distance",)),
    ("RatecodeID", "BIGINT", ("RatecodeID",)),
    ("store_and_fwd_flag", "VARCHAR", ("store_and_fwd_flag",)),
    ("PULocationID", "INTEGER", ("PULocationID",)),
    ("DOLocationID", "INTEGER", ("DOLocationID",)),
    ("payment_type", "BIGINT", ("payment_type",)),
    ("fare_amount", "DOUBLE", ("fare_amount",)),
    ("extra", "DOUBLE", ("extra",)),
    ("mta_tax", "DOUBLE", ("mta_tax",)),
    ("tip_amount", "DOUBLE", ("tip_amount",)),
    ("tolls_amount", "DOUBLE", ("tolls_amount",)),
    ("improvement_surcharge", "DOUBLE", ("improvement_surcharge",)),
    ("total_amount", "DOUBLE", ("total_amount",)),
    ("congestion_surcharge", "DOUBLE", ("congestion_surcharge",)),
    ("airport_fee", "DOUBLE", ("airport_fee", "Airport_fee")),
    ("cbd_congestion_fee", "DOUBLE", ("cbd_congestion_fee",)),
]

BATCH_COLUMNS: list[tuple[str, str]] = [
    ("source_file", "VARCHAR"),       # parquet file name
    ("source_month", "DATE"),         # first day of the file's month (from file name)
    ("load_run_id", "VARCHAR"),       # etl.etl_run_log.run_id
    ("load_timestamp", "TIMESTAMP"),  # when the batch was written
    ("batch_id", "INTEGER"),          # 1..n: order of the month within the run
]

ZONE_COLUMNS: list[tuple[str, str]] = [
    ("LocationID", "INTEGER"),
    ("Borough", "VARCHAR"),
    ("Zone", "VARCHAR"),
    ("service_zone", "VARCHAR"),
]

FILE_MONTH_RE = re.compile(r"(\d{4})-(\d{2})\.parquet$")


def _ddl(table: str, cols: list[tuple[str, str]]) -> str:
    body = ",\n    ".join(f'"{c}" {t}' for c, t in cols)
    return f"CREATE TABLE IF NOT EXISTS {table} (\n    {body}\n);"


STAGING_DDL = "\n".join([
    _ddl("staging.stg_yellow_trips", [(c, t) for c, t, _ in YELLOW_COLUMNS] + BATCH_COLUMNS),
    _ddl("staging.stg_taxi_zone_lookup", ZONE_COLUMNS + [("load_run_id", "VARCHAR"), ("load_timestamp", "TIMESTAMP")]),
])


def ensure_staging(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(STAGING_DDL)


# --------------------------------------------------------------------------
# Planning: which months to load in this run (task 1.4)
# --------------------------------------------------------------------------
@dataclass
class MonthTask:
    source_month: date
    file: Path | None   # None = month in range but file not downloaded
    forced: bool        # explicitly requested reload


def available_files() -> dict[date, Path]:
    """Parquet files on disk, keyed by the month in their file name."""
    pattern = source_cfg("yellow_trips")["path_pattern"]
    folder = repo_path(str(Path(pattern).parent))
    files = {}
    for f in sorted(folder.glob(Path(pattern).name)):
        m = FILE_MONTH_RE.search(f.name)
        if m:
            files[date(int(m[1]), int(m[2]), 1)] = f
    return files


def plan_months(
    con: duckdb.DuckDBPyConnection, reload_months: list[str] | None = None, full_reload: bool = False
) -> tuple[list[MonthTask], date | None]:
    """Months to process = config range, after the watermark, plus forced reloads.

    * full_reload        -> every month in range, forced
    * reload_months      -> those months, forced (even if <= watermark)
    * otherwise          -> months after etl.watermark.last_loaded_month; each one is
                            skipped later if staging already holds the same file.
    """
    cfg = source_cfg("yellow_trips")
    in_range = month_range(int(cfg["start_year"]), int(cfg["end_year"]))
    files = available_files()
    watermark = get_watermark(con, "yellow_trips")

    forced = {parse_month(m) for m in (reload_months or []) if m.strip()}
    bad = sorted(m for m in forced if m not in in_range)
    if bad:
        raise ValueError(f"reload_months outside config range {cfg['start_year']}–{cfg['end_year']}: {bad}")

    tasks = []
    for month in in_range:
        is_forced = full_reload or month in forced
        if is_forced or watermark is None or month > watermark:
            tasks.append(MonthTask(month, files.get(month), is_forced))
    return tasks, watermark


# --------------------------------------------------------------------------
# Yellow Taxi: one month = one transaction (task 1.2 + 1.3)
# --------------------------------------------------------------------------
def build_select(con: duckdb.DuckDBPyConnection, file: Path) -> tuple[str, list[str], list[str]]:
    """SELECT list mapping the file's columns onto stg_yellow_trips.

    Returns (select_sql, missing_columns_filled_with_null, unexpected_source_columns).
    """
    src_cols = [r[0] for r in con.execute(
        "SELECT name FROM parquet_schema(?) WHERE name <> 'schema' AND num_children IS NULL",
        [str(file)],
    ).fetchall()]
    by_lower = {c.lower(): c for c in src_cols}
    used, missing, exprs = set(), [], []
    for target, typ, aliases in YELLOW_COLUMNS:
        src = next((by_lower[a.lower()] for a in aliases if a.lower() in by_lower), None)
        if src is None:
            exprs.append(f'CAST(NULL AS {typ}) AS "{target}"')
            missing.append(target)
        else:
            exprs.append(f'CAST("{src}" AS {typ}) AS "{target}"')
            used.add(src)
    unexpected = [c for c in src_cols if c not in used]
    return ",\n    ".join(exprs), missing, unexpected


def parquet_row_count(con: duckdb.DuckDBPyConnection, file: Path) -> int:
    """Row count from the parquet footer (no data scan)."""
    return con.execute("SELECT num_rows FROM parquet_file_metadata(?)", [str(file)]).fetchone()[0] or 0


def load_yellow_month(
    con: duckdb.DuckDBPyConnection, task: MonthTask, run_id: str, batch_id: int, logger=print
) -> dict:
    """Replace staging rows of one source_month with the content of its parquet file.

    DELETE + INSERT run in ONE transaction, so a failure leaves the previous
    data of that month untouched. Row counts are reconciled (file == staging).
    """
    with step_log(con, run_id, STEP_LOAD_STAGING, task.source_month) as info:
        if task.file is None:
            info.update(status="skipped", error_message="source file not found (run scripts/download_tlc_data.py)")
            return info

        rows_read = parquet_row_count(con, task.file)
        info["rows_read"] = rows_read

        if not task.forced:
            existing = con.execute(
                "SELECT count(*) FROM staging.stg_yellow_trips WHERE source_month = ? AND source_file = ?",
                [task.source_month, task.file.name],
            ).fetchone()[0]
            if existing == rows_read:
                info.update(status="skipped", rows_loaded=0, rows_rejected=0,
                            error_message=f"already in staging ({existing} rows from {task.file.name})")
                return info

        select_sql, missing, unexpected = build_select(con, task.file)
        if missing:
            logger(f"  {task.file.name}: columns missing in file, loaded as NULL: {missing}")
        if unexpected:
            logger(f"  WARNING {task.file.name}: unexpected source columns ignored (schema drift?): {unexpected}")

        con.execute("BEGIN TRANSACTION")
        try:
            con.execute("DELETE FROM staging.stg_yellow_trips WHERE source_month = ?", [task.source_month])
            rows_loaded = con.execute(
                f"""
                INSERT INTO staging.stg_yellow_trips
                SELECT
                    {select_sql},
                    ? AS source_file, ? AS source_month, ? AS load_run_id,
                    ? AS load_timestamp, ? AS batch_id
                FROM read_parquet(?)
                """,
                [task.file.name, task.source_month, run_id, datetime.now(), batch_id, str(task.file)],
            ).fetchone()[0]
            if rows_loaded != rows_read:
                raise RuntimeError(f"row count mismatch: file {rows_read} vs inserted {rows_loaded}")
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        info.update(rows_loaded=rows_loaded, rows_rejected=0)
        return info


# --------------------------------------------------------------------------
# Taxi Zone Lookup CSV: full reload only when the content changed
# --------------------------------------------------------------------------
def load_zone_lookup(con: duckdb.DuckDBPyConnection, run_id: str, force: bool = False) -> dict:
    path = repo_path(source_cfg("taxi_zone_lookup")["path_pattern"])
    with step_log(con, run_id, STEP_LOAD_ZONE_LOOKUP) as info:
        header = path.read_text(encoding="utf-8-sig").splitlines()[0]
        found = [h.strip().strip('"') for h in header.split(",")]
        expected = [c for c, _ in ZONE_COLUMNS]
        if found != expected:
            raise ValueError(f"{path.name}: header {found} != expected {expected}")

        cols = "{" + ", ".join(f"'{c}': '{t}'" for c, t in ZONE_COLUMNS) + "}"
        src = f"read_csv(?, header = true, columns = {cols}, nullstr = '')"
        info["rows_read"] = con.execute(f"SELECT count(*) FROM {src}", [str(path)]).fetchone()[0]

        diff = con.execute(
            f"""
            SELECT count(*) FROM (
                (SELECT * FROM {src} EXCEPT ALL SELECT LocationID, Borough, Zone, service_zone FROM staging.stg_taxi_zone_lookup)
                UNION ALL
                (SELECT LocationID, Borough, Zone, service_zone FROM staging.stg_taxi_zone_lookup EXCEPT ALL SELECT * FROM {src})
            )
            """,
            [str(path), str(path)],
        ).fetchone()[0]
        if diff == 0 and not force:
            info.update(status="skipped", rows_loaded=0, rows_rejected=0,
                        error_message="source unchanged since last load")
            return info

        con.execute("BEGIN TRANSACTION")
        try:
            con.execute("DELETE FROM staging.stg_taxi_zone_lookup")
            rows_loaded = con.execute(
                f"INSERT INTO staging.stg_taxi_zone_lookup SELECT *, ?, ? FROM {src}",
                [run_id, datetime.now(), str(path)],
            ).fetchone()[0]
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        info.update(rows_loaded=rows_loaded, rows_rejected=0)
        return info


# --------------------------------------------------------------------------
# Taxi Zones shapefile: validate in place for dim_zone (task 3.2 reads it)
# --------------------------------------------------------------------------
def check_zone_shapefile(con: duckdb.DuckDBPyConnection, run_id: str) -> dict:
    shp = repo_path(source_cfg("taxi_zones_boundary")["path_pattern"])
    with step_log(con, run_id, STEP_CHECK_SHAPEFILE) as info:
        missing = [shp.with_suffix(e).name for e in (".shp", ".shx", ".dbf", ".prj") if not shp.with_suffix(e).exists()]
        if missing:
            raise FileNotFoundError(f"shapefile parts missing: {missing}")
        prj = shp.with_suffix(".prj").read_text(encoding="utf-8", errors="ignore")
        if "Long_Island" not in prj:
            raise ValueError(f"unexpected CRS in {shp.with_suffix('.prj').name} (expected NAD83 / NY Long Island ftUS)")

        con.execute("LOAD spatial")
        n_poly, n_ids, n_invalid = con.execute(
            "SELECT count(*), count(DISTINCT LocationID), count(*) FILTER (WHERE NOT ST_IsValid(geom)) FROM ST_Read(?)",
            [str(shp)],
        ).fetchone()
        not_in_lookup = con.execute(
            """
            SELECT list(DISTINCT s.LocationID ORDER BY s.LocationID) FROM ST_Read(?) s
            ANTI JOIN staging.stg_taxi_zone_lookup z ON z.LocationID = s.LocationID
            """,
            [str(shp)],
        ).fetchone()[0] or []
        if not_in_lookup:
            raise ValueError(f"LocationIDs in shapefile but not in lookup: {not_in_lookup}")
        info.update(rows_read=n_poly, polygons=n_poly, location_ids=n_ids, invalid_geometries=n_invalid)
        if n_invalid:
            # Not an error for loading, but dim_zone must repair them before ST_Centroid.
            info["error_message"] = f"note: {n_invalid} invalid geometries, use ST_MakeValid in dim_zone"
        return info
