select
    rate_code_key::smallint as rate_code_key,
    rate_code_id::smallint as rate_code_id,
    rate_code_name
from (values
    (-1, -1, 'Unknown'),
    (1, 1, 'Standard rate'),
    (2, 2, 'JFK'),
    (3, 3, 'Newark'),
    (4, 4, 'Nassau or Westchester'),
    (5, 5, 'Negotiated fare'),
    (6, 6, 'Group ride')
) as rate_codes(rate_code_key, rate_code_id, rate_code_name)
