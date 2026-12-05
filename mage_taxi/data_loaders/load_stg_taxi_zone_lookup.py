from mage_taxi.utils.etl import staging as st
from mage_taxi.utils.etl.settings import connect

if 'data_loader' not in globals():
    from mage_ai.data_preparation.decorators import data_loader
if 'test' not in globals():
    from mage_ai.data_preparation.decorators import test


@data_loader
def load_stg_taxi_zone_lookup(run: dict, *args, **kwargs):
    """
    Task 1.2 – Taxi Zone Lookup CSV -> staging.stg_taxi_zone_lookup.
    Full replace in one transaction, only when the file content changed
    (otherwise logged as 'skipped'). Values kept as in the CSV (N/A, Unknown...).
    """
    force = str(kwargs.get('full_reload', False)).lower() in ('1', 'true', 'yes')
    with connect() as con:
        info = st.load_zone_lookup(con, run['run_id'], force=force)
        staged = con.execute('SELECT count(*) FROM staging.stg_taxi_zone_lookup').fetchone()[0]
    print(f"zone lookup: {info['status']}  rows_read={info.get('rows_read')}  "
          f"rows_loaded={info.get('rows_loaded')}  rows_in_staging={staged}")
    return {**run, 'zone_lookup': {'status': info['status'], 'rows_in_staging': staged}}


@test
def test_output(output, *args) -> None:
    assert output['zone_lookup']['rows_in_staging'] == 265, output['zone_lookup']
