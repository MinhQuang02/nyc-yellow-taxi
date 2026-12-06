from mage_taxi.utils.etl import orchestration as orch
from mage_taxi.utils.etl.settings import repo_path, source_cfg

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def dbt_dds(run: dict, *args, **kwargs):
    """
    Task 1.5 – step dbt_dds: dbt run --select dds (8 dimensions + fact_trip,
    tasks 3.1–3.3). Skipped if an earlier step failed.
    """
    boundary = source_cfg('taxi_zones_boundary')
    dbt_vars = {
        'taxi_zone_shapefile': str(repo_path(boundary['path_pattern'])),
        'taxi_zone_source_crs': boundary['source_crs'],
        'taxi_zone_target_crs': boundary['target_crs'],
    }
    info = orch.dbt_step(run, orch.STEP_DBT_DDS, [['run', '--select', 'dds']], dbt_vars)
    return {**run, orch.STEP_DBT_DDS: info['status']}
