-- One row per clean trip, including both reversal rows and standalone refunds.
select
    s.trip_id,
    coalesce(pd.date_key, -1) as pickup_date_key,
    coalesce(dd.date_key, -1) as dropoff_date_key,
    s.pickup_hour as pickup_time_key,
    s.dropoff_hour as dropoff_time_key,
    coalesce(pz.zone_key, -1) as pickup_zone_key,
    coalesce(dz.zone_key, -1) as dropoff_zone_key,
    coalesce(v.vendor_key, -1::smallint) as vendor_key,
    coalesce(p.payment_type_key, -1::smallint) as payment_type_key,
    coalesce(r.rate_code_key, -1::smallint) as rate_code_key,
    coalesce(g.passenger_group_key, -1::smallint) as passenger_group_key,
    b.distance_band_key,
    s.passenger_count,
    s.trip_distance,
    s.duration_min,
    s.speed_mph,
    s.fare_amount,
    s.extra_net,
    s.mta_tax,
    s.improvement_surcharge,
    coalesce(s.congestion_surcharge, 0::decimal(10, 2)) as congestion_surcharge,
    coalesce(s.airport_fee, 0::decimal(10, 2)) as airport_fee,
    coalesce(s.cbd_congestion_fee, 0::decimal(10, 2)) as cbd_congestion_fee,
    s.tolls_amount,
    s.tip_amount,
    s.total_amount,
    s.is_valid_duration,
    s.is_zero_distance,
    s.is_outlier,
    s.is_reversal,
    s.is_refund,
    s.is_amount_mismatch
from {{ ref('stg_yellow_trips_clean') }} as s
left join {{ ref('dim_date') }} as pd on pd.full_date = s.pickup_date
left join {{ ref('dim_date') }} as dd on dd.full_date = s.dropoff_date
left join {{ ref('dim_zone') }} as pz on pz.location_id = s.pu_location_id
left join {{ ref('dim_zone') }} as dz on dz.location_id = s.do_location_id
left join {{ ref('dim_vendor') }} as v on v.vendor_id = s.vendor_id
left join {{ ref('dim_payment_type') }} as p on p.payment_type_id = s.payment_type_id
left join {{ ref('dim_rate_code') }} as r on r.rate_code_id = s.rate_code_id
left join {{ ref('dim_passenger_group') }} as g
    on s.passenger_count >= g.min_passengers
    and (s.passenger_count <= g.max_passengers or g.max_passengers is null)
left join {{ ref('dim_distance_band') }} as b
    on (s.trip_distance = 0 and b.min_miles = b.max_miles)
    or (s.trip_distance > 0 and s.trip_distance >= b.min_miles
        and (s.trip_distance < b.max_miles or b.max_miles is null))
