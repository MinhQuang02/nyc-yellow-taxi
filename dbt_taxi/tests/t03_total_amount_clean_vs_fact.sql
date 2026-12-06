-- Compare signed totals before any reporting filters, with a one-cent tolerance.
with clean as (
    select coalesce(sum(total_amount), 0) as clean_total
    from {{ ref('stg_yellow_trips_clean') }}
),

fact as (
    select coalesce(sum(total_amount), 0) as fact_total
    from {{ ref('fact_trip') }}
)

select clean_total, fact_total, fact_total - clean_total as difference
from clean cross join fact
where abs(fact_total - clean_total) > 0.01
