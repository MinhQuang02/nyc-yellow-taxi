select
    passenger_group_key::smallint as passenger_group_key,
    group_name,
    min_passengers::smallint as min_passengers,
    max_passengers::smallint as max_passengers
from (values
    (-1, 'Unknown', null, null),
    (1, 'Solo', 1, 1),
    (2, '2–4', 2, 4),
    (3, '5+', 5, null)
) as passenger_groups(passenger_group_key, group_name, min_passengers, max_passengers)
