{#
  Data-quality helpers for the clean / quarantine models (Người 2, tasks 2.1–2.4).
#}

{#
  Body of a one-row CTE with one boolean per rule code: TRUE when the rule is
  listed in etl.data_quality_rule with status 'A'. A missing rule or status 'I'
  gives FALSE, so the model skips that rule (task 2.4: the ETL runs only the
  rules that are switched on).

    with rules as ({{ dq_rule_flags(['R04', 'R05']) }})  -> columns r04_on, r05_on
#}
{% macro dq_rule_flags(rule_codes) -%}
    select
    {%- for code in rule_codes %}
        coalesce(bool_or(rule_code = '{{ code }}' and status = 'A'), false) as {{ code | lower }}_on
        {{- "," if not loop.last }}
    {%- endfor %}
    from {{ ref('data_quality_rule') }}
{%- endmacro %}


{#
  The 20 Yellow Taxi columns of staging.stg_yellow_trips (Bảng 33), metadata
  excluded. Used for trip_id and for the exact-duplicate check (R15).
#}
{% macro yellow_source_columns() -%}
    {{ return([
        'VendorID', 'tpep_pickup_datetime', 'tpep_dropoff_datetime', 'passenger_count',
        'trip_distance', 'RatecodeID', 'store_and_fwd_flag', 'PULocationID', 'DOLocationID',
        'payment_type', 'fare_amount', 'extra', 'mta_tax', 'tip_amount', 'tolls_amount',
        'improvement_surcharge', 'total_amount', 'congestion_surcharge', 'airport_fee',
        'cbd_congestion_fee'
    ]) }}
{%- endmacro %}


{#
  Sum of the normalised amount components that total_amount should equal
  (R12/R13, T10). extra_net already removes the fees VendorID 1 folds into
  extra; missing fees count as 0.
#}
{% macro amount_components(prefix='') -%}
    ({{ prefix }}fare_amount + {{ prefix }}extra_net + {{ prefix }}mta_tax + {{ prefix }}tip_amount
     + {{ prefix }}tolls_amount + {{ prefix }}improvement_surcharge
     + coalesce({{ prefix }}congestion_surcharge, 0) + coalesce({{ prefix }}airport_fee, 0)
     + coalesce({{ prefix }}cbd_congestion_fee, 0))
{%- endmacro %}
