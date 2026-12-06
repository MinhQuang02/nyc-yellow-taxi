select
    vendor_key::smallint as vendor_key,
    vendor_id::smallint as vendor_id,
    vendor_name,
    vendor_short,
    vendor_id = 1 as folds_fees_into_extra
from (values
    (-1, -1, 'Unknown', 'Unknown'),
    (1, 1, 'Creative Mobile Technologies', 'CMT'),
    (2, 2, 'Curb Mobility', 'Curb'),
    (3, 6, 'Myle Technologies', 'Myle'),
    (4, 7, 'Helix', 'Helix')
) as vendors(vendor_key, vendor_id, vendor_name, vendor_short)
