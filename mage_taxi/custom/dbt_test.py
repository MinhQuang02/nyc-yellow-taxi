from mage_taxi.utils.etl import orchestration as orch

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def dbt_test(run: dict, *args, **kwargs):
    """
    Task 1.5 – test pass 1 (step dbt_test): every dbt test except T12
    (column tests, relationships, T01–T10). The result is written to
    etl.etl_run_log; failing tests are listed in error_message and stop the
    watermark update. The block itself does not raise, so the later steps
    can log 'skipped' – etl_run_summary fails the pipeline at the end.
    """
    info = orch.dbt_step(run, orch.STEP_DBT_TEST, [['test', '--exclude', orch.T12_TEST]],
                         dbt_vars={'run_id': run['run_id']})
    return {**run, orch.STEP_DBT_TEST: info['status']}
