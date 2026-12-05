from mage_taxi.utils.etl import orchestration as orch

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom
if 'test' not in globals():
    from mage_ai.data_preparation.decorators import test


@custom
def update_watermark(run: dict, *args, **kwargs):
    """
    Task 1.5 – if both dbt test passes succeeded (no failed step in this run):
    set etl.watermark(yellow_trips) to the last month of the contiguous chain
    in staging, log step update_watermark, close the write connection and
    check that another process can open the file read-only (Power BI ODBC).
    Otherwise log 'skipped' and keep the old watermark.
    """
    info = orch.update_watermark(run)
    return {**run, 'watermark_before': info['watermark_before'],
            'watermark_after': info['watermark_after'],
            'write_lock_released': info['write_lock_released']}


@test
def test_lock_released(output, *args) -> None:
    assert output['write_lock_released'], 'DuckDB write lock not released'
