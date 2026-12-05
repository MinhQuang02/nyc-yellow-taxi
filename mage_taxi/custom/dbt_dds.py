from mage_taxi.utils.etl import orchestration as orch

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def dbt_dds(run: dict, *args, **kwargs):
    """
    Task 1.5 – step dbt_dds: dbt run --select dds (8 dimensions + fact_trip,
    tasks 3.1–3.3). Skipped if an earlier step failed.
    """
    info = orch.dbt_step(run, orch.STEP_DBT_DDS, [['run', '--select', 'dds']])
    return {**run, orch.STEP_DBT_DDS: info['status']}
