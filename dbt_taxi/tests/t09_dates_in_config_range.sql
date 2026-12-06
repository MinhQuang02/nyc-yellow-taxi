-- Validate the pickup role by its date key. The extra calendar day is for drop-offs.
select f.trip_id, f.pickup_date_key, d.full_date, cfg.start_year, cfg.end_year
from {{ ref('fact_trip') }} as f
left join {{ ref('dim_date') }} as d on d.date_key = f.pickup_date_key
left join {{ source('etl', 'source_config') }} as cfg on cfg.source_name = 'yellow_trips'
where d.full_date is null
    or cfg.start_year is null
    or cfg.end_year is null
    or d.full_date < make_date(cfg.start_year, 1, 1)
    or d.full_date >= make_date(cfg.end_year + 1, 1, 1)
