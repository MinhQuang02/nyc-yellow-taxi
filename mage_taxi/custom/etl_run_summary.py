import pandas as pd

from mage_taxi.utils.etl.settings import connect

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def etl_run_summary(run: dict, *args, **kwargs):
    """
    Last block: every etl_run_log row of this run in execution order, with the
    per-month reconciliation (rows read from the file vs rows now in
    staging.stg_yellow_trips, task 1.3). Raises (fails the pipeline, also
    with `mage run` which skips @test blocks by default) if a step failed or a
    month does not reconcile – the watermark was then kept.
    """
    with connect(read_only=True) as con:
        df = con.execute(
            """
            WITH log AS (
                SELECT step_name, source_month, started_at, status, rows_read, rows_loaded,
                       rows_rejected, error_message
                FROM etl.etl_run_log WHERE run_id = ?
            ), stg AS (
                SELECT source_month, count(*) AS rows_in_staging, any_value(source_file) AS source_file
                FROM staging.stg_yellow_trips GROUP BY source_month
            )
            SELECT l.step_name, l.source_month, l.status, s.source_file,
                   l.rows_read, l.rows_loaded, l.rows_rejected,
                   CASE WHEN l.step_name = 'load_staging' THEN s.rows_in_staging END AS rows_in_staging,
                   CASE WHEN l.step_name = 'load_staging' AND l.rows_read IS NOT NULL
                        THEN l.rows_read = s.rows_in_staging END AS file_equals_staging,
                   l.error_message
            FROM log l LEFT JOIN stg s USING (source_month)
            ORDER BY l.started_at, l.source_month
            """,
            [run['run_id']],
        ).df()
        total = con.execute('SELECT count(*) FROM staging.stg_yellow_trips').fetchone()[0]
        wm = con.execute(
            "SELECT last_loaded_month, last_run_id FROM etl.watermark WHERE source_system = 'yellow_trips'"
        ).fetchone()
    print(f"run_id={run['run_id']}  steps={len(df)}  " + str(df['status'].value_counts().to_dict()))
    print(f'staging.stg_yellow_trips total rows = {total:,}')
    print(f"watermark(yellow_trips): {run.get('watermark')} -> {wm[0]}  (last_run_id={wm[1]})")

    problems = [f"{r.step_name}{'' if pd.isna(r.source_month) else ' ' + str(r.source_month)[:7]}: {r.error_message}"
                for r in df[df['status'] == 'failed'].itertuples()]
    problems += [f'load_staging {m}: file rows != staging rows'
                 for m in df.loc[df['file_equals_staging'] == False, 'source_month']]  # noqa: E712
    if problems:
        print(df.to_string(max_colwidth=80))
        raise RuntimeError('run failed, watermark kept: ' + ' | '.join(problems))
    return df
