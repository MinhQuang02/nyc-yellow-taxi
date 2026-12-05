from datetime import date
from pathlib import Path

from mage_taxi.utils.etl import staging as st
from mage_taxi.utils.etl.settings import connect

if 'data_loader' not in globals():
    from mage_ai.data_preparation.decorators import data_loader


@data_loader
def load_stg_yellow_trips(run: dict, *args, **kwargs):
    """
    Tasks 1.2 + 1.3 – Yellow Taxi parquet -> staging.stg_yellow_trips, one month per transaction.

    For each planned month: DELETE that source_month + INSERT the file (with
    source_file, source_month, load_run_id, load_timestamp, batch_id), then check
    file rows == inserted rows. A month already in staging from the same file is
    skipped unless forced. Every month gets a row in etl.etl_run_log. A failing
    month is rolled back and logged, the others continue; later steps are then
    skipped (watermark kept) and etl_run_summary fails the pipeline.
    """
    results, failures, batch_id = [], [], 0
    with connect() as con:
        for p in run['plan']:
            task = st.MonthTask(
                source_month=date.fromisoformat(p['source_month']),
                file=Path(p['file']) if p['file'] else None,
                forced=p['forced'],
            )
            if task.file is not None:
                batch_id += 1
            try:
                info = st.load_yellow_month(con, task, run['run_id'], batch_id)
            except Exception as exc:
                failures.append(f"{p['source_month']}: {exc}")
                info = {'status': 'failed', 'error_message': str(exc)}
            print(f"{p['source_month'][:7]}  {info['status']:<8} read={info.get('rows_read')}  "
                  f"loaded={info.get('rows_loaded')}  {info.get('error_message') or ''}")
            results.append({'source_month': p['source_month'], **{k: info.get(k) for k in ('status', 'rows_read', 'rows_loaded')}})

    if failures:
        # Not raised here: the dbt steps log 'skipped', the watermark is kept,
        # and etl_run_summary fails the pipeline with the full list.
        print(f'{len(failures)} month(s) failed (see etl.etl_run_log): ' + ' | '.join(failures))
    return {**run, 'yellow_trips': results}
