-- Reconciliation of the clean / quarantine step (Người 2, task 2.3).
-- Not run by `dbt run`; compile, then run the statements read-only:
--   docker compose run --rm dbt compile --select nguoi2_doi_soat
--   docker compose run --rm shell -c "duckdb -readonly warehouse/nyc_taxi.duckdb \
--       < dbt_taxi/target/compiled/dbt_taxi/analyses/nguoi2_doi_soat.sql"
-- Results are written up in README (section 2c).

-- 1. Routing: raw = clean + R02 + R15 (profiling: 59 R02, 5 R15)
select
    (select count(*) from {{ source('staging', 'stg_yellow_trips') }})              as raw_rows,
    (select count(*) from {{ ref('stg_yellow_trips_clean') }})                      as clean_rows,
    (select count(*) from {{ ref('reject_yellow_trips') }} where reject_rule = 'R02') as reject_r02,
    (select count(*) from {{ ref('reject_yellow_trips') }} where reject_rule = 'R15') as reject_r15;

-- 2. R03: kept trips whose pickup month differs from the file month (profiling T2: 634, of which 59 out of range)
select count(*) as pickup_outside_file_month
from {{ ref('stg_yellow_trips_clean') }}
where date_trunc('month', pickup_datetime) <> source_month;

-- 3. Flags R04–R09, R13 (row counts)
select
    count(*) filter (where not is_valid_duration)   as invalid_duration_r04,
    count(*) filter (where is_zero_distance)        as zero_distance_r05,
    count(*) filter (where is_outlier)              as outlier_r06_r11,
    count(*) filter (where is_reversal)             as reversal_rows_r07,
    count(*) filter (where is_refund)               as refund_rows_r08,
    count(*) filter (where is_flex_fare)            as flex_fare_r09,
    count(*) filter (where is_amount_mismatch)      as amount_mismatch_r13
from {{ ref('stg_yellow_trips_clean') }};

-- 4. R07/R08: negatives, pairs and keys with several candidates on one side
with neg as (
    select pickup_datetime, dropoff_datetime, pu_location_id, -total_amount as amount, count(*) as n_neg
    from {{ ref('stg_yellow_trips_clean') }} where total_amount < 0 group by all
),
pos as (
    select pickup_datetime, dropoff_datetime, pu_location_id, total_amount as amount, count(*) as n_pos
    from {{ ref('stg_yellow_trips_clean') }} where total_amount > 0 group by all
)
select
    sum(n.n_neg)                                                    as negative_rows,
    sum(least(n.n_neg, coalesce(p.n_pos, 0)))                       as pairs_matched,
    sum(n.n_neg) - sum(least(n.n_neg, coalesce(p.n_pos, 0)))        as negatives_unmatched_refunds,
    count(*) filter (where n.n_neg > 1 or p.n_pos > 1)              as keys_with_several_candidates,
    sum(greatest(coalesce(p.n_pos, 0) - n.n_neg, 0))                as positives_left_unpaired
from neg as n
left join pos as p using (pickup_datetime, dropoff_datetime, pu_location_id, amount);

-- 5. R17: total_amount = 0 by payment type (profiling M2: 11 863 rows)
select payment_type_id, count(*) as zero_total_trips,
       count(*) filter (where is_reversal) as of_which_reversal
from {{ ref('stg_yellow_trips_clean') }}
where total_amount = 0
group by payment_type_id
order by payment_type_id;

-- 6. Derived fields: recompute and compare (expect 0 mismatches)
select
    count(*) filter (where is_valid_duration
                       and abs(duration_min - date_diff('second', pickup_datetime, dropoff_datetime) / 60.0) > 0.01) as bad_duration,
    count(*) filter (where speed_mph is not null
                       and abs(speed_mph - trip_distance / (date_diff('second', pickup_datetime, dropoff_datetime) / 3600.0)) > 0.01) as bad_speed,
    count(*) filter (where vendor_id = 1
                       and extra_net <> extra - coalesce(congestion_surcharge, 0) - coalesce(airport_fee, 0) - coalesce(cbd_congestion_fee, 0)) as bad_extra_net_v1,
    count(*) filter (where vendor_id <> 1 and extra_net <> extra) as bad_extra_net_other,
    count(*) filter (where pickup_date < date '2025-01-01' and cbd_congestion_fee <> 0) as cbd_before_2025
from {{ ref('stg_yellow_trips_clean') }};

-- 7. R13 by vendor (profiling: VendorID 7 does not split surcharges into extra)
select vendor_id,
       count(*) filter (where payment_type_id <> 0) as non_flex_trips,
       count(*) filter (where is_amount_mismatch)   as amount_mismatch,
       round(100.0 * count(*) filter (where is_amount_mismatch)
             / nullif(count(*) filter (where payment_type_id <> 0), 0), 2) as pct_mismatch
from {{ ref('stg_yellow_trips_clean') }}
group by vendor_id
order by vendor_id;

-- 8. R13, recorded separately (Bảng 32): cash trips with a tip (profiling M5: 3 359) and CBD fee
--    before it started on 2025-01-05 (profiling M6: 406, read from staging because R01 sets the
--    fee to 0 in clean for pickups before 2025)
select
    (select count(*) from {{ ref('stg_yellow_trips_clean') }}
      where payment_type_id = 2 and tip_amount > 0)                                     as cash_with_tip,
    (select count(*) from {{ source('staging', 'stg_yellow_trips') }}
      where cbd_congestion_fee > 0 and tpep_pickup_datetime < timestamp '2025-01-05')   as cbd_before_start_raw,
    (select count(*) from {{ source('staging', 'stg_yellow_trips') }}
      where cbd_congestion_fee > 0 and tpep_pickup_datetime < timestamp '2025-01-01')   as of_which_before_2025_set_to_0;
