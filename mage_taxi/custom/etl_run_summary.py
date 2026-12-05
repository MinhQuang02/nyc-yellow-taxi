from mage_taxi.utils.etl.settings import connect

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom
if 'test' not in globals():
    from mage_ai.data_preparation.decorators import test


@custom
def etl_run_summary(run: dict, *args, **kwargs):
    """
    Task 1.3 – reconcile this run: per source_month, rows read from the file
    (etl_run_log) vs rows currently in staging.stg_yellow_trips.
    Returns a table shown in the Mage UI.
    """
    with connect() as con:
        df = con.execute(
            """
            WITH log AS (
                SELECT step_name, source_month, status, rows_read, rows_loaded, error_message
                FROM etl.etl_run_log WHERE run_id = ?
            ), stg AS (
                SELECT source_month, count(*) AS rows_in_staging, any_value(source_file) AS source_file
                FROM staging.stg_yellow_trips GROUP BY source_month
            )
            SELECT l.step_name, l.source_month, l.status, s.source_file,
                   l.rows_read, l.rows_loaded, s.rows_in_staging,
                   CASE WHEN l.step_name = 'load_staging' AND l.rows_read IS NOT NULL
                        THEN l.rows_read = s.rows_in_staging END AS file_equals_staging,
                   l.error_message
            FROM log l LEFT JOIN stg s USING (source_month)
            ORDER BY l.step_name DESC, l.source_month
            """,
            [run['run_id']],
        ).df()
        total = con.execute('SELECT count(*) FROM staging.stg_yellow_trips').fetchone()[0]
    print(f"run_id={run['run_id']}  steps={len(df)}  " + str(df['status'].value_counts().to_dict()))
    print(f'staging.stg_yellow_trips total rows = {total:,}')
    return df


@test
def test_reconciliation(df, *args) -> None:
    bad = df[df['file_equals_staging'] == False]  # noqa: E712
    assert bad.empty, f'file rows != staging rows for: {bad["source_month"].tolist()}'
    assert not (df['status'] == 'failed').any(), 'failed steps in this run'
