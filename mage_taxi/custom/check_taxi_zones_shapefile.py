from mage_taxi.utils.etl import staging as st
from mage_taxi.utils.etl.settings import connect

if 'custom' not in globals():
    from mage_ai.data_preparation.decorators import custom
if 'test' not in globals():
    from mage_ai.data_preparation.decorators import test


@custom
def check_taxi_zones_shapefile(run: dict, *args, **kwargs):
    """
    Task 1.2 – prepare the Taxi Zones shapefile for dim_zone (task 3.2).
    It stays in data/raw/taxi_zones (dbt reads it with ST_Read); this block
    checks the parts, the CRS (NAD83 / NY Long Island ftUS) and that every
    LocationID exists in staging.stg_taxi_zone_lookup.
    """
    with connect() as con:
        info = st.check_zone_shapefile(con, run['run_id'])
    print(f"shapefile: {info['status']}  polygons={info['polygons']}  "
          f"location_ids={info['location_ids']}  invalid_geometries={info['invalid_geometries']}")
    return {**run, 'shapefile': {k: info[k] for k in ('status', 'polygons', 'location_ids', 'invalid_geometries')}}


@test
def test_output(output, *args) -> None:
    assert output['shapefile']['polygons'] == 263, output['shapefile']
