{#
  Task 2.2 – quarantine.reject_yellow_trips (design doc Bảng 35).
  Rows routed away from the clean table by R02 (pickup year out of range) or
  R15 (exact duplicate), with every staging column (source values and load
  batch metadata) kept as loaded, plus the rule, a reason and the time it was
  rejected. Together with stg_yellow_trips_clean it covers staging exactly
  once per source_month (test T01).
#}
{{ config(materialized='table', schema='quarantine') }}

select
    {%- for col in yellow_source_columns() %}
    {{ col }},
    {%- endfor %}
    source_file,
    source_month,
    load_run_id,
    load_timestamp,
    batch_id,
    route as reject_rule,
    case route
        when 'R02' then 'Ngày đón ngoài phạm vi năm {{ var("start_year") }}–{{ var("end_year") }}'
        when 'R15' then 'Trùng hoàn toàn 20 cột nguồn với một bản ghi đã giữ lại'
    end as reject_reason,
    current_timestamp::timestamp as rejected_at
from {{ ref('int_yellow_trips_routed') }}
where route in ('R02', 'R15')
