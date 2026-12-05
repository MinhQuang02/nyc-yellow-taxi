from mage_taxi.utils.etl import orchestration as orch

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def dbt_test_t12(run: dict, *args, **kwargs):
    """
    Task 1.5 – test pass 2 (step dbt_test_t12): T12 t12_etl_log_complete for
    this run_id and the months planned by etl_start_run. Runs after the
    dbt_test row is logged so T12 can check it. Skipped if pass 1 failed.
    """
    info = orch.dbt_step(run, orch.STEP_DBT_TEST_T12, [['test', '--select', orch.T12_TEST]],
                         dbt_vars=orch.t12_vars(run))
    return {**run, orch.STEP_DBT_TEST_T12: info['status']}
