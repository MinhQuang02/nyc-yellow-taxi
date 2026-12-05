"""End-to-end check of the development environment.

Verifies pinned versions, source files, and that Mage, dbt, DuckDB and the
geo stack can all reach the shared warehouse file. Creates the 4 warehouse
schemas (staging, quarantine, dds, etl) if they do not exist yet; nothing
else is written.

    docker compose run --rm shell -c "python scripts/check_env.py"
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads(Path(os.environ.get("NYC_TAXI_CONFIG", REPO_ROOT / "config.toml")).read_text("utf-8"))
DUCKDB_PATH = os.environ.get("DUCKDB_PATH", str(REPO_ROOT / CONFIG["warehouse"]["path"]))

EXPECTED = {
    "duckdb": os.environ.get("DUCKDB_VERSION", "1.5.6"),
    "dbt-core": "1.10.20",
    "dbt-duckdb": "1.10.1",
    "mage-ai": os.environ.get("MAGE_VERSION_EXPECTED", "0.9.81"),
}

results: list[tuple[str, bool, str]] = []


def check(name: str):
    def deco(fn):
        try:
            detail = fn() or ""
            results.append((name, True, str(detail)))
        except Exception as exc:  # report every failure, don't stop
            results.append((name, False, f"{type(exc).__name__}: {exc}"))
        return fn
    return deco


@check("python 3.11")
def _():
    assert sys.version_info[:2] == (3, 11), sys.version
    return sys.version.split()[0]


@check("pinned packages")
def _():
    got = {pkg: version(pkg) for pkg in EXPECTED}
    bad = {k: (v, EXPECTED[k]) for k, v in got.items() if v != EXPECTED[k]}
    assert not bad, f"got/expected: {bad}"
    pandas_v = version("pandas")
    assert int(pandas_v.split(".")[0]) < 3, f"pandas {pandas_v} must be <3 for Mage"
    return ", ".join(f"{k} {v}" for k, v in got.items()) + f", pandas {pandas_v}, pyarrow {version('pyarrow')}"


@check("duckdb CLI == python duckdb")
def _():
    out = subprocess.run(["duckdb", "--version"], capture_output=True, text=True, check=True).stdout
    assert out.split()[0].lstrip("v") == EXPECTED["duckdb"], out
    return out.strip()


@check("source files")
def _():
    src = CONFIG["sources"]
    csv = REPO_ROOT / src["taxi_zone_lookup"]["path_pattern"]
    shp = REPO_ROOT / src["taxi_zones_boundary"]["path_pattern"]
    assert csv.exists(), f"missing {csv}"
    for ext in (".shp", ".shx", ".dbf", ".prj"):
        assert shp.with_suffix(ext).exists(), f"missing {shp.with_suffix(ext)}"
    parquet = sorted((REPO_ROOT / Path(src["yellow_trips"]["path_pattern"]).parent).glob("*.parquet"))
    note = "" if parquet else " (no parquet yet: run scripts/download_tlc_data.py)"
    return f"zone csv + shapefile ok, {len(parquet)} yellow parquet file(s){note}"


@check("duckdb warehouse (read/write + schemas + spatial)")
def _():
    import duckdb

    Path(DUCKDB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(DUCKDB_PATH) as con:
        for schema in CONFIG["warehouse"]["schemas"]:
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        con.execute("LOAD spatial")
        n_csv = con.execute(
            "SELECT count(*) FROM read_csv_auto(?)", [str(REPO_ROOT / CONFIG["sources"]["taxi_zone_lookup"]["path_pattern"])]
        ).fetchone()[0]
        n_shp = con.execute(
            "SELECT count(*) FROM ST_Read(?)", [str(REPO_ROOT / CONFIG["sources"]["taxi_zones_boundary"]["path_pattern"])]
        ).fetchone()[0]
        schemas = [r[0] for r in con.execute(
            "SELECT schema_name FROM information_schema.schemata WHERE catalog_name = current_database() ORDER BY 1"
        ).fetchall()]
    assert n_csv == 265, f"zone lookup rows {n_csv} != 265"
    assert n_shp == 263, f"shapefile polygons {n_shp} != 263"
    return f"{DUCKDB_PATH} | schemas={schemas} | lookup={n_csv} rows, shapefile={n_shp} polygons"


@check("duckdb reads yellow parquet")
def _():
    import duckdb

    folder = REPO_ROOT / Path(CONFIG["sources"]["yellow_trips"]["path_pattern"]).parent
    files = sorted(folder.glob("*.parquet"))
    if not files:
        return "skipped (no parquet downloaded yet)"
    n = duckdb.sql(f"SELECT count(*) FROM read_parquet('{files[0]}')").fetchone()[0]
    return f"{files[0].name}: {n:,} rows"


@check("geopandas shapefile -> WGS84")
def _():
    import geopandas as gpd

    gdf = gpd.read_file(REPO_ROOT / CONFIG["sources"]["taxi_zones_boundary"]["path_pattern"])
    pts = gdf.to_crs(CONFIG["sources"]["taxi_zones_boundary"]["target_crs"]).geometry.representative_point()
    assert pts.y.between(40.4, 41.0).all() and pts.x.between(-74.3, -73.6).all(), "centroids outside NYC"
    return f"geopandas {gpd.__version__}, crs {gdf.crs.to_epsg()} -> 4326, lat {pts.y.min():.3f}..{pts.y.max():.3f}"


@check("mage io_config -> duckdb")
def _():
    from mage_ai.io.config import ConfigFileLoader
    from mage_ai.io.duckdb import DuckDB

    cfg = ConfigFileLoader(str(REPO_ROOT / "mage_taxi" / "io_config.yaml"), "default")
    loader = DuckDB.with_config(cfg)
    df = loader.load("SELECT current_database() AS db, version() AS v")
    loader.close() if hasattr(loader, "close") else None
    return f"db={df['db'][0]} version={df['v'][0]}"


@check("dbt debug (profile + duckdb connection)")
def _():
    proc = subprocess.run(["dbt", "debug"], cwd=REPO_ROOT / "dbt_taxi", capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return "All checks passed" if "All checks passed" in proc.stdout else proc.stdout.splitlines()[-1]


@check("dbt parse")
def _():
    proc = subprocess.run(["dbt", "parse"], cwd=REPO_ROOT / "dbt_taxi", capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return "project parses"


@check("mage sees dbt project")
def _():
    p = REPO_ROOT / "mage_taxi" / "dbt" / "dbt_taxi" / "dbt_project.yml"
    assert p.exists(), f"{p} missing: is ./dbt_taxi mounted into mage_taxi/dbt/dbt_taxi?"
    return str(p.parent)


if __name__ == "__main__":
    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name:<{width}}  {detail}")
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)
