{#
  Task 2.2 – route every staging row to exactly one branch (design doc §5,
  R02 checked before R15 so each rejected row carries one rule code):

    R02    pickup year outside var('start_year')..var('end_year')   -> quarantine
    R15    exact copy of an earlier row (all 20 source columns equal) -> quarantine
    clean  everything else                                            -> stg_yellow_trips_clean

  trip_id: DuckDB's 64-bit hash of the 20 source columns (metadata excluded),
  shifted from UBIGINT onto the BIGINT range. Identical rows share a trip_id, so
  once R15 has removed the copies it identifies one row (unique test on clean).

  R15 keeps the first copy in a stable order (source_month, load_timestamp,
  source_file, batch_id). The exact comparison on all 20 columns runs only on
  rows whose trip_id occurs more than once, so the 90M-row table is not sorted.

  Ephemeral: inlined into stg_yellow_trips_clean and reject_yellow_trips.
#}
{{ config(materialized='ephemeral') }}

{%- set src_cols = yellow_source_columns() %}

with rules as (
    {{ dq_rule_flags(['R02']) }}
),

keyed as (
    select
        s.*,
        (hash({{ src_cols | join(', ') }})::hugeint - 9223372036854775808)::bigint as trip_id,
        rules.r02_on
            and (s.tpep_pickup_datetime is null
                 or year(s.tpep_pickup_datetime) not between {{ var('start_year') }} and {{ var('end_year') }})
            as is_out_of_range
    from {{ source('staging', 'stg_yellow_trips') }} as s
    cross join rules
),

-- in-range trip_ids seen more than once: exact duplicates (or a hash collision,
-- which the full-column comparison below keeps apart)
repeated_ids as (
    select trip_id
    from keyed
    where not is_out_of_range
    group by trip_id
    having count(*) > 1
)

select k.*, case when k.is_out_of_range then 'R02' else 'clean' end as route
from keyed as k
where k.is_out_of_range
   or not exists (select 1 from repeated_ids as r where r.trip_id = k.trip_id)

union all

select
    k.*,
    case
        when row_number() over (
            partition by {{ src_cols | join(', ') }}
            order by k.source_month, k.load_timestamp, k.source_file, k.batch_id
        ) > 1 then 'R15'
        else 'clean'
    end as route
from keyed as k
where not k.is_out_of_range
  and exists (select 1 from repeated_ids as r where r.trip_id = k.trip_id)
