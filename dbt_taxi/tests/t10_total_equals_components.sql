-- T10 total_equals_components (Người 2, task 2.5) – singular test, passes with 0 rows.
--
-- For payment types other than 0 (Flex Fare) and rows not flagged
-- is_amount_mismatch (R13), total_amount must equal the normalised components
-- fare + extra_net + mta_tax + tip + tolls + improvement + congestion + airport
-- + cbd (missing fees = 0) within 0.01 USD. extra_net removes the fees that
-- VendorID 1 folds into extra (R12), so those trips are not counted twice.

select
    trip_id,
    vendor_id,
    payment_type_id,
    total_amount,
    {{ amount_components() }} as components,
    total_amount - {{ amount_components() }} as difference
from {{ ref('stg_yellow_trips_clean') }}
where payment_type_id <> 0
  and not is_amount_mismatch
  and abs(total_amount - {{ amount_components() }}) > 0.01
