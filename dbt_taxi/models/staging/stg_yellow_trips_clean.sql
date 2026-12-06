{#
  Tasks 2.1 + 2.3 – staging.stg_yellow_trips_clean (design doc Bảng 34).
  One row per staging row kept after R02 and R15. Rebuilt from the whole of
  staging on every run, so reversal pairs (R07) are matched across months.

    R01  snake_case names, explicit types; cbd_congestion_fee = 0 before 2025
    R03  pickup in another month than its file is kept; dates/hours come from
         the actual timestamps (source_month stays for per-file reconciliation)
    R04  is_valid_duration: 0 < duration <= 6 h; else duration_min/speed_mph NULL
    R05  is_zero_distance
    R06  is_outlier: > 100 mi, > 80 mph, total > 1000 USD (R11: passenger_count > 6)
    R07  is_reversal: a negative total matched one-to-one with a positive row of
         the same pickup/dropoff time, pickup zone and absolute total
    R08  is_refund: negative total left unmatched by R07
    R09  Flex Fare (payment_type 0) kept: rate code NULL/99 -> -1, store-and-fwd
         NULL -> 'U', congestion/airport fee NULL kept as NULL
    R12  extra_net = extra - folded fees for VendorID 1, = extra otherwise
    R13  is_amount_mismatch: total differs from the normalised components by
         more than 0.01 USD (payment types other than 0)
    R17  total_amount = 0 kept (counted per payment type in analyses/)

  R04–R06 are applied only while active in etl.data_quality_rule (task 2.4).
#}
{{ config(materialized='table') }}

with rules as (
    {{ dq_rule_flags(['R04', 'R05', 'R06']) }}
),

typed as (
    select
        trip_id,
        VendorID::smallint                                    as vendor_id,
        tpep_pickup_datetime                                  as pickup_datetime,
        tpep_dropoff_datetime                                 as dropoff_datetime,
        passenger_count::smallint                             as passenger_count,
        trip_distance::decimal(9, 2)                          as trip_distance,
        case when RatecodeID is null or RatecodeID = 99 then -1
             else RatecodeID end::smallint                    as rate_code_id,
        coalesce(store_and_fwd_flag, 'U')                     as store_and_fwd_flag,
        PULocationID::smallint                                as pu_location_id,
        DOLocationID::smallint                                as do_location_id,
        payment_type::smallint                                as payment_type_id,
        fare_amount::decimal(10, 2)                           as fare_amount,
        extra::decimal(10, 2)                                 as extra,
        mta_tax::decimal(10, 2)                               as mta_tax,
        tip_amount::decimal(10, 2)                            as tip_amount,
        tolls_amount::decimal(10, 2)                          as tolls_amount,
        improvement_surcharge::decimal(10, 2)                 as improvement_surcharge,
        congestion_surcharge::decimal(10, 2)                  as congestion_surcharge,
        airport_fee::decimal(10, 2)                           as airport_fee,
        case when tpep_pickup_datetime < date '2025-01-01' then 0
             else cbd_congestion_fee end::decimal(10, 2)      as cbd_congestion_fee,
        total_amount::decimal(10, 2)                          as total_amount,
        date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) as duration_sec,
        source_month,
        load_run_id
    from {{ ref('int_yellow_trips_routed') }}
    where route = 'clean'
),

-- R07: one-to-one matching of reversal pairs -------------------------------
negatives as (
    select trip_id, pickup_datetime, dropoff_datetime, pu_location_id, -total_amount as amount
    from typed
    where total_amount < 0
),

positives as (
    -- only positive rows that share a key with some negative row
    select t.trip_id, t.pickup_datetime, t.dropoff_datetime, t.pu_location_id, t.total_amount as amount
    from typed as t
    where t.total_amount > 0
      and exists (
          select 1 from negatives as n
          where n.pickup_datetime = t.pickup_datetime
            and n.dropoff_datetime = t.dropoff_datetime
            and n.pu_location_id = t.pu_location_id
            and n.amount = t.total_amount
      )
),

-- k-th negative of a key is paired with the k-th positive of the same key
-- (stable order by trip_id); surplus rows on either side stay unpaired
reversal_pairs as (
    select n.trip_id as negative_trip_id, p.trip_id as positive_trip_id
    from (
        select *, row_number() over (
            partition by pickup_datetime, dropoff_datetime, pu_location_id, amount order by trip_id) as k
        from negatives
    ) as n
    join (
        select *, row_number() over (
            partition by pickup_datetime, dropoff_datetime, pu_location_id, amount order by trip_id) as k
        from positives
    ) as p
      using (pickup_datetime, dropoff_datetime, pu_location_id, amount, k)
),

reversal_ids as (
    select negative_trip_id as trip_id from reversal_pairs
    union all
    select positive_trip_id from reversal_pairs
),

-- derived measures and flags ----------------------------------------------
derived as (
    select
        t.*,
        case when t.vendor_id = 1
             then t.extra - coalesce(t.congestion_surcharge, 0) - coalesce(t.airport_fee, 0)
                          - coalesce(t.cbd_congestion_fee, 0)
             else t.extra end::decimal(10, 2)                         as extra_net,
        case when rules.r04_on then t.duration_sec > 0 and t.duration_sec <= 6 * 3600
             else true end                                            as is_valid_duration,
        rules.r05_on,
        rules.r06_on,
        r.trip_id is not null                                         as is_reversal
    from typed as t
    cross join rules
    left join reversal_ids as r on r.trip_id = t.trip_id
),

measured as (
    select
        *,
        case when is_valid_duration then round(duration_sec / 60.0, 2)::decimal(10, 2) end as duration_min,
        case when is_valid_duration and duration_sec > 0 and trip_distance > 0
             then round(trip_distance / (duration_sec / 3600.0), 2)::decimal(10, 2) end as speed_mph
    from derived
)

select
    trip_id,
    vendor_id,
    pickup_datetime,
    dropoff_datetime,
    pickup_datetime::date                                             as pickup_date,
    hour(pickup_datetime)::smallint                                   as pickup_hour,
    dropoff_datetime::date                                            as dropoff_date,
    hour(dropoff_datetime)::smallint                                  as dropoff_hour,
    passenger_count,
    trip_distance,
    rate_code_id,
    store_and_fwd_flag,
    pu_location_id,
    do_location_id,
    payment_type_id,
    fare_amount,
    extra,
    extra_net,
    mta_tax,
    tip_amount,
    tolls_amount,
    improvement_surcharge,
    congestion_surcharge,
    airport_fee,
    cbd_congestion_fee,
    total_amount,
    duration_min,
    speed_mph,
    -- flags are never NULL: a NULL input (e.g. speed_mph of an invalid duration) counts as "not met"
    coalesce(is_valid_duration, false)                                as is_valid_duration,
    coalesce(r05_on and trip_distance = 0, false)                     as is_zero_distance,
    coalesce(r06_on and (trip_distance > 100 or speed_mph > 80 or total_amount > 1000), false)
        or coalesce(passenger_count > 6, false)                       as is_outlier,
    is_reversal,
    coalesce(total_amount < 0 and not is_reversal, false)             as is_refund,
    coalesce(payment_type_id <> 0
        and abs(total_amount - {{ amount_components() }}) > 0.01, false) as is_amount_mismatch,
    coalesce(payment_type_id = 0, false)                              as is_flex_fare,
    source_month,
    load_run_id
from measured
