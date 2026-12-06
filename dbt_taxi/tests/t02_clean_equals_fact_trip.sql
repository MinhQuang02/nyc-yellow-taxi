-- Each trip_id must occur exactly once in both clean and fact.
with trips as (
    select trip_id, true as in_clean
    from {{ ref('stg_yellow_trips_clean') }}

    union all

    select trip_id, false as in_clean
    from {{ ref('fact_trip') }}
)

select
    trip_id,
    count(*) filter (where in_clean) as clean_rows,
    count(*) filter (where not in_clean) as fact_rows
from trips
group by trip_id
having trip_id is null or clean_rows <> 1 or fact_rows <> 1
