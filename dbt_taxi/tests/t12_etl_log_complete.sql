-- T12 etl_log_complete (Người 1, task 1.5) – singular test, passes with 0 rows.
--
-- For one run of the Mage pipeline nyc_taxi_etl, returns every problem in
-- etl.etl_run_log:
--   * an expected month with no load_staging row, or a status other than
--     success / skipped (skipped = unchanged in staging or file not downloaded)
--   * a run-wide step missing or with a wrong status:
--       load_zone_lookup, check_zone_shapefile  -> success | skipped
--       dbt_clean, dbt_dds, dbt_test           -> success
--   * any row of the run with status failed
--   * a (step_name, source_month) logged more than once
--
-- Mage runs it as test pass 2, after the dbt_test row is logged:
--   dbt test --select t12_etl_log_complete
--            --vars '{"run_id": "...", "expected_months": ["2024-01-01", ...]}'
-- Without vars it checks the latest run of nyc_taxi_etl and the months of the
-- yellow_trips range after the current watermark.

{% set run_id = var('run_id', none) %}
{% set expected_months = var('expected_months', none) %}

with run_log as (
    select *
    from {{ source('etl', 'etl_run_log') }}
    where run_id = (
        {%- if run_id %}
        select '{{ run_id | replace("'", "''") }}'
        {%- else %}
        select run_id from {{ source('etl', 'etl_run_log') }}
        where pipeline_name = 'nyc_taxi_etl'
        order by started_at desc limit 1
        {%- endif %}
    )
),

checked_run as (
    select
        {%- if run_id %} '{{ run_id | replace("'", "''") }}'
        {%- else %} (select any_value(run_id) from run_log)
        {%- endif %} as run_id
),

expected_month as (
    {%- if expected_months is not none %}
    {%- set months = expected_months.split(',') if expected_months is string else expected_months %}
    {%- set months = months | map('trim') | reject('equalto', '') | list %}
    {%- if months | length > 0 %}
    select cast(m as date) as source_month
    from (values {% for m in months %}('{{ m }}'){{ ", " if not loop.last }}{% endfor %}) as t(m)
    {%- else %}
    select cast(null as date) as source_month where false
    {%- endif %}
    {%- else %}
    select cast(m as date) as source_month
    from (
        select unnest(generate_series(make_date(start_year, 1, 1), make_date(end_year, 12, 1),
                                      interval 1 month)) as m
        from {{ source('etl', 'source_config') }}
        where source_name = 'yellow_trips'
    )
    where cast(m as date) > coalesce(
        (select last_loaded_month from {{ source('etl', 'watermark') }}
         where source_system = 'yellow_trips'),
        date '1900-01-01')
    {%- endif %}
),

expected_step as (
    select 'load_staging' as step_name, source_month, ['success', 'skipped'] as ok_status
    from expected_month
    union all
    select step_name, cast(null as date), ok_status
    from (values
        ('load_zone_lookup',     ['success', 'skipped']),
        ('check_zone_shapefile', ['success', 'skipped']),
        ('dbt_clean',            ['success']),
        ('dbt_dds',              ['success']),
        ('dbt_test',             ['success'])
    ) as t(step_name, ok_status)
),

missing_or_wrong_status as (
    select
        e.step_name,
        e.source_month,
        case
            when count(l.run_id) = 0 then 'missing'
            -- 'failed' rows are reported once, by the failed CTE below
            when not list_contains(e.ok_status, any_value(l.status))
                and any_value(l.status) <> 'failed' then 'status ' || any_value(l.status) || ', expected ' || array_to_string(e.ok_status, '/')
        end as problem
    from expected_step as e
    left join run_log as l
        on l.step_name = e.step_name
        and l.source_month is not distinct from e.source_month
    group by e.step_name, e.source_month, e.ok_status
),

failed as (
    select step_name, source_month, 'failed: ' || coalesce(error_message, '') as problem
    from run_log
    where status = 'failed'
),

duplicated as (
    select step_name, source_month, 'logged ' || count(*) || ' times' as problem
    from run_log
    group by step_name, source_month
    having count(*) > 1
),

problems as (
    select * from missing_or_wrong_status where problem is not null
    union all select * from failed
    union all select * from duplicated
)

select c.run_id, p.step_name, p.source_month, p.problem
from problems as p
cross join checked_run as c
order by p.step_name, p.source_month
