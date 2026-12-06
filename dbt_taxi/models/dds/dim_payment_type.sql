select
    payment_type_key::smallint as payment_type_key,
    payment_type_id::smallint as payment_type_id,
    payment_type_name
from (values
    (-1, -1, 'Unknown'),
    (1, 0, 'Flex Fare'),
    (2, 1, 'Credit card'),
    (3, 2, 'Cash'),
    (4, 3, 'No charge'),
    (5, 4, 'Dispute'),
    (6, 5, 'Unknown'),
    (7, 6, 'Voided trip')
) as payment_types(payment_type_key, payment_type_id, payment_type_name)
