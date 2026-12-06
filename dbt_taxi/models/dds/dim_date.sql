with calendar as (
    select unnest(generate_series(
        make_date(start_year, 1, 1),
        make_date(end_year + 1, 1, 1),
        interval 1 day
    ))::date as full_date
    from {{ source('etl', 'source_config') }}
    where source_name = 'yellow_trips'
)

select
    strftime(full_date, '%Y%m%d')::integer as date_key,
    full_date,
    isodow(full_date)::smallint as day_of_week,
    dayname(full_date) as day_name,
    isodow(full_date) >= 6 as is_weekend,
    day(full_date)::smallint as day_of_month,
    week(full_date)::smallint as week_of_year,
    month(full_date)::smallint as month_number,
    monthname(full_date) as month_name,
    quarter(full_date)::smallint as quarter,
    year(full_date)::smallint as year,
    strftime(full_date, '%Y-%m') as year_month
from calendar

union all

select -1, null, null, 'Unknown', null, null, null, null, 'Unknown', null, null, null
