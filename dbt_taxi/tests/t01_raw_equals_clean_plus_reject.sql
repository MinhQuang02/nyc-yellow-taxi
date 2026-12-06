-- T01 raw_equals_clean_plus_reject (Người 2, task 2.5) – singular test, passes with 0 rows.
--
-- Per source_month: rows in staging.stg_yellow_trips = rows in
-- stg_yellow_trips_clean + rows in quarantine.reject_yellow_trips, i.e. every
-- staging row went to exactly one branch. Also returns rejected rows whose
-- reject_rule is not R02 / R15.
-- With the 24 profiled files the expected rejects are 59 R02 and 5 R15.

with raw as (
    select source_month, count(*) as n
    from {{ source('staging', 'stg_yellow_trips') }}
    group by source_month
),

clean as (
    select source_month, count(*) as n
    from {{ ref('stg_yellow_trips_clean') }}
    group by source_month
),

rejected as (
    select source_month, count(*) as n
    from {{ ref('reject_yellow_trips') }}
    group by source_month
),

counts as (
    select
        coalesce(r.source_month, c.source_month, q.source_month) as source_month,
        coalesce(r.n, 0) as raw_rows,
        coalesce(c.n, 0) as clean_rows,
        coalesce(q.n, 0) as reject_rows
    from raw as r
    full join clean as c on c.source_month = r.source_month
    full join rejected as q on q.source_month = coalesce(r.source_month, c.source_month)
)

select source_month, raw_rows, clean_rows, reject_rows, 'raw <> clean + reject' as problem
from counts
where raw_rows <> clean_rows + reject_rows

union all

select source_month, null, null, count(*), 'invalid reject_rule: ' || coalesce(reject_rule, 'NULL')
from {{ ref('reject_yellow_trips') }}
where reject_rule is null or reject_rule not in ('R02', 'R15')
group by source_month, reject_rule
