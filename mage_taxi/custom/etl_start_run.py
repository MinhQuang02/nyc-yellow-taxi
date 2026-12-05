from mage_taxi.utils.etl import metadata as md
from mage_taxi.utils.etl import staging as st
from mage_taxi.utils.etl.settings import connect, duckdb_path

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom
if 'test' not in globals():
    from mage_ai.data_preparation.decorators import test


@custom
def etl_start_run(*args, **kwargs):
    """
    Task 1.4 – start a run: create schemas/etl tables, sync etl.source_config
    from config.toml, read etl.watermark and plan the months to load.

    Pipeline variables (Run@once / trigger runtime variables):
      reload_months: "2024-01,2024-02"  force reload these months
      full_reload:   true               force reload every month in range
    """
    reload_months = [m for m in str(kwargs.get('reload_months') or '').split(',') if m.strip()]
    full_reload = str(kwargs.get('full_reload', False)).lower() in ('1', 'true', 'yes')

    run_id = md.new_run_id()
    with connect() as con:
        md.ensure_metadata(con)
        st.ensure_staging(con)
        sources = md.sync_source_config(con)
        tasks, watermark = st.plan_months(con, reload_months, full_reload)

    plan = [
        {'source_month': t.source_month.isoformat(), 'file': str(t.file) if t.file else None, 'forced': t.forced}
        for t in tasks
    ]
    print(f'run_id={run_id}  warehouse={duckdb_path()}')
    print(f'watermark(yellow_trips)={watermark}  months planned={len(plan)}  '
          f'forced={sum(p["forced"] for p in plan)}  missing files={sum(p["file"] is None for p in plan)}')
    return {
        'run_id': run_id,
        'watermark': watermark.isoformat() if watermark else None,
        'sources': [s['source_name'] for s in sources if s['enabled']],
        'plan': plan,
    }


@test
def test_output(output, *args) -> None:
    assert output['run_id'], 'run_id missing'
    assert 'yellow_trips' in output['sources'], 'yellow_trips source disabled in config.toml'
