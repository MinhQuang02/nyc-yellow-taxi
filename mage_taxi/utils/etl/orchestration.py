"""Task 1.5 – dbt steps, the two dbt test passes and the watermark.

Order (design doc, "Thứ tự kiểm thử trong Mage"):
    dbt_clean     dbt seed + dbt run --exclude dds    (clean, quarantine, etl seeds)
    dbt_dds       dbt run --select dds                (8 dimensions + fact_trip)
    dbt_test      pass 1: dbt test --exclude t12_etl_log_complete
    dbt_test_t12  pass 2: dbt test --select t12_etl_log_complete
                  (after the dbt_test row is logged, so T12 can check it)
    update_watermark
                  only when every step of the run passed; then the write
                  connection is closed and the file lock is checked so
                  Power BI (ODBC, read-only) can refresh.

Gate: once a step of the run is 'failed', every later step is logged as
'skipped' with the reason and the watermark keeps its old value.

dbt runs as a subprocess: DuckDB allows one writer per file, so this Python
process must not hold a connection while dbt works (every block uses
`with connect() as con:` and closes it before calling dbt).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from mage_taxi.utils.etl import metadata as md
from mage_taxi.utils.etl.settings import connect, duckdb_path, month_range, source_cfg

STEP_DBT_CLEAN = "dbt_clean"
STEP_DBT_DDS = "dbt_dds"
STEP_DBT_TEST = "dbt_test"
STEP_DBT_TEST_T12 = "dbt_test_t12"
STEP_UPDATE_WATERMARK = "update_watermark"

T12_TEST = "t12_etl_log_complete"
WATERMARK_SOURCE = "yellow_trips"

DBT_PROJECT_DIR = Path(os.environ.get("DBT_PROJECT_DIR", Path(__file__).resolve().parents[3] / "dbt_taxi"))


# --------------------------------------------------------------------- dbt ---
@dataclass
class DbtResult:
    command: list[str]
    returncode: int
    nodes: list[dict] = field(default_factory=list)  # run_results.json "results"
    output: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def n_ok(self) -> int:
        return sum(n["status"] in ("success", "pass") for n in self.nodes)

    @property
    def problems(self) -> list[dict]:
        return [n for n in self.nodes if n["status"] not in ("success", "pass", "skipped")]


def run_dbt(args: list[str], dbt_vars: dict | None = None, logger=print) -> DbtResult:
    """Run one dbt command in a subprocess and read target/run_results.json."""
    cmd = ["dbt", *args, "--project-dir", str(DBT_PROJECT_DIR)]
    if dbt_vars:
        cmd += ["--vars", json.dumps(dbt_vars)]
    results_file = DBT_PROJECT_DIR / "target" / "run_results.json"
    results_file.unlink(missing_ok=True)  # never read a previous command's results

    logger("$ " + " ".join(a if " " not in a else f"'{a}'" for a in cmd))
    env = {**os.environ, "DBT_USE_COLORS": "false"}
    proc = subprocess.run(cmd, cwd=DBT_PROJECT_DIR, capture_output=True, text=True, env=env)
    output = (proc.stdout or "") + (proc.stderr or "")
    for line in output.splitlines():
        # keep the block output short: dbt summary lines + failures only
        if "Configuration paths exist" in line:  # empty model folders until tasks 2.x/3.x
            continue
        if any(k in line for k in ("PASS", "FAIL", "ERROR", "WARN", "Done.", "OK created", "Nothing to do", "Completed")):
            logger("  " + line.strip())

    nodes = []
    if results_file.exists():
        for r in json.loads(results_file.read_text(encoding="utf-8")).get("results", []):
            nodes.append({
                "unique_id": r.get("unique_id"),
                "name": (r.get("unique_id") or "").split(".")[-1],
                "status": r.get("status"),
                "failures": r.get("failures"),
                "message": r.get("message"),
            })
    return DbtResult(cmd, proc.returncode, nodes, output)


def _dbt_error_message(results: list[DbtResult]) -> str | None:
    lines = []
    for res in results:
        for n in res.problems:
            fails = f" ({n['failures']} rows)" if n.get("failures") else ""
            detail = ""
            if n["status"] == "error" and n.get("message"):  # SQL/compile error: keep the first line
                detail = " – " + " ".join(n["message"].split())[:300]
            lines.append(f"{n['status']}: {n['name']}{fails}{detail}")
        if not res.ok and not res.problems:  # e.g. compilation error: no node results
            tail = [l for l in res.output.splitlines() if l.strip()][-5:]
            lines.append(f"`{' '.join(res.command[:3])}` exit {res.returncode}: " + " | ".join(tail))
    return "; ".join(lines) or None


# -------------------------------------------------------------------- gate ---
def failed_steps(con, run_id: str) -> list[str]:
    """'step' or 'step YYYY-MM' for every failed row of the run."""
    rows = con.execute(
        """
        SELECT step_name || coalesce(' ' || strftime(source_month, '%Y-%m'), '')
        FROM etl.etl_run_log WHERE run_id = ? AND status = 'failed'
        ORDER BY started_at, step_name, source_month
        """,
        [run_id],
    ).fetchall()
    return [r[0] for r in rows]


def _skip_reason(failed: list[str], watermark: date | None) -> str:
    shown = ", ".join(failed[:5]) + (f" (+{len(failed) - 5})" if len(failed) > 5 else "")
    return f"upstream step failed: {shown}; watermark kept at {watermark or 'NULL'}"


def dbt_step(run: dict, step_name: str, commands: list[list[str]], dbt_vars: dict | None = None,
             logger=print) -> dict:
    """Run dbt commands as one logged step (source_month NULL), honouring the gate."""
    run_id = run["run_id"]
    started_at = datetime.now()
    with connect() as con:
        failed = failed_steps(con, run_id)
        if failed:
            watermark = md.get_watermark(con, WATERMARK_SOURCE)
            info = {"status": "skipped", "error_message": _skip_reason(failed, watermark)}
            md.write_log(con, run_id=run_id, step_name=step_name, source_month=None,
                         started_at=started_at, **info)
            logger(f"{step_name}: skipped – {info['error_message']}")
            return info
    # connection closed: dbt needs the write lock

    results = []
    for args in commands:
        res = run_dbt(args, dbt_vars, logger)
        results.append(res)
        if not res.ok:
            break
    ok = all(r.ok for r in results)
    info = {
        "status": "success" if ok else "failed",
        "rows_loaded": sum(r.n_ok for r in results),           # nodes built / tests passed
        "rows_rejected": sum(len(r.problems) for r in results),  # nodes / tests failed
        "error_message": _dbt_error_message(results),
    }
    if ok and not any(r.nodes for r in results):
        info["error_message"] = "nothing selected (no dbt nodes yet)"
    with connect() as con:
        md.write_log(con, run_id=run_id, step_name=step_name, source_month=None,
                     started_at=started_at, **info)
    logger(f"{step_name}: {info['status']}  ok={info['rows_loaded']}  failed={info['rows_rejected']}"
           + (f"  – {info['error_message']}" if info["error_message"] else ""))
    return info


def t12_vars(run: dict) -> dict:
    """dbt vars for T12: this run and the months it was expected to load."""
    return {"run_id": run["run_id"], "expected_months": [p["source_month"] for p in run["plan"]]}


# --------------------------------------------------------------- watermark ---
def contiguous_month(con, run_id: str) -> date | None:
    """Last month of the unbroken chain, from the first month of the configured
    range, of months present in staging and not failed in this run."""
    cfg = source_cfg(WATERMARK_SOURCE)
    staged = {r[0] for r in con.execute(
        "SELECT DISTINCT source_month FROM staging.stg_yellow_trips").fetchall()}
    failed = {r[0] for r in con.execute(
        """SELECT source_month FROM etl.etl_run_log
           WHERE run_id = ? AND step_name = ? AND status = 'failed'""",
        [run_id, md.STEP_LOAD_STAGING]).fetchall()}
    last = None
    for month in month_range(int(cfg["start_year"]), int(cfg["end_year"])):
        if month not in staged or month in failed:
            break
        last = month
    return last


def update_watermark(run: dict, logger=print) -> dict:
    """Advance etl.watermark if every step passed, close the connection, check the lock."""
    run_id = run["run_id"]
    started_at = datetime.now()
    with connect() as con:
        old = md.get_watermark(con, WATERMARK_SOURCE)
        failed = failed_steps(con, run_id)
        if failed:
            info = {"status": "skipped", "error_message": _skip_reason(failed, old)}
            md.write_log(con, run_id=run_id, step_name=STEP_UPDATE_WATERMARK, source_month=None,
                         started_at=started_at, **info)
        else:
            new = contiguous_month(con, run_id)
            con.execute("BEGIN")
            con.execute(
                """UPDATE etl.watermark SET last_loaded_month = ?, last_run_id = ?, updated_at = now()
                   WHERE source_system = ?""",
                [new, run_id, WATERMARK_SOURCE],
            )
            start_year = int(source_cfg(WATERMARK_SOURCE)["start_year"])
            months = (new.year - start_year) * 12 + new.month if new else 0  # length of the chain
            info = {"status": "success", "rows_loaded": months,
                    "error_message": f"watermark {old} -> {new}"}
            md.write_log(con, run_id=run_id, step_name=STEP_UPDATE_WATERMARK, source_month=None,
                         started_at=started_at, **info)
            con.execute("COMMIT")
        current = md.get_watermark(con, WATERMARK_SOURCE)
        con.execute("CHECKPOINT")  # flush the WAL so readers see the final file
    # `with` closed the write connection. Prove the lock is free: a separate
    # process opens the file read-only, as the Power BI ODBC DSN will.
    lock_free, detail = check_write_lock_released()
    logger(f"{STEP_UPDATE_WATERMARK}: {info['status']} – {info['error_message']}")
    logger(f"write connection closed; read-only open from another process: "
           f"{'OK' if lock_free else 'FAILED'} {detail}")
    if not lock_free:
        raise RuntimeError(f"DuckDB file still locked after closing the write connection: {detail}")
    return {**info, "watermark_before": old and old.isoformat(),
            "watermark_after": current and current.isoformat(), "write_lock_released": lock_free}


def check_write_lock_released(path: str | None = None) -> tuple[bool, str]:
    path = path or duckdb_path()
    code = ("import duckdb,sys; c=duckdb.connect(sys.argv[1], read_only=True); "
            "print(c.execute(\"SELECT last_loaded_month FROM etl.watermark "
            "WHERE source_system='yellow_trips'\").fetchone()[0]); c.close()")
    proc = subprocess.run([sys.executable, "-c", code, path], capture_output=True, text=True)
    out = (proc.stdout or proc.stderr).strip().splitlines()
    return proc.returncode == 0, (f"(watermark read back: {out[-1]})" if proc.returncode == 0
                                  else (out[-1] if out else f"exit {proc.returncode}"))
