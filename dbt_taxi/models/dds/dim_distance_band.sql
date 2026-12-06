select
    distance_band_key::smallint as distance_band_key,
    band_name,
    min_miles::decimal(9, 2) as min_miles,
    max_miles::decimal(9, 2) as max_miles
from (values
    (1, '0', 0, 0),
    (2, '<1', 0, 1),
    (3, '1–3', 1, 3),
    (4, '3–5', 3, 5),
    (5, '5–10', 5, 10),
    (6, '10–20', 10, 20),
    (7, '20+', 20, null)
) as distance_bands(distance_band_key, band_name, min_miles, max_miles)
