from mage_taxi.utils.etl import orchestration as orch
from mage_taxi.utils.etl.settings import source_cfg

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def dbt_clean(run: dict, *args, **kwargs):
    """
    Task 1.5 – step dbt_clean: dbt seed (etl.data_quality_rule, ...) then
    dbt run for every model outside models/dds (stg_yellow_trips_clean,
    quarantine.reject_yellow_trips – tasks 2.1–2.4), rebuilt from all of staging.
    Logged as one row (source_month NULL); skipped if an earlier step failed.
    """
    source = source_cfg('yellow_trips')
    dbt_vars = {key: int(source[key]) for key in ('start_year', 'end_year')}
    info = orch.dbt_step(run, orch.STEP_DBT_CLEAN, [['seed'], ['run', '--exclude', 'dds']], dbt_vars)
    return {**run, orch.STEP_DBT_CLEAN: info['status']}
