{% set shapefile = var('taxi_zone_shapefile', '/home/src/data/raw/taxi_zones/taxi_zones.shp') %}
{% set source_crs = var('taxi_zone_source_crs', 'EPSG:2263') %}
{% set target_crs = var('taxi_zone_target_crs', 'EPSG:4326') %}

-- Repair invalid polygons and combine parts sharing an ID before computing the centroid.
with shapes as (
    select
        LocationID as location_id,
        st_union_agg(st_makevalid(geom)) as geometry
    from st_read('{{ shapefile | replace("'", "''") }}')
    where LocationID not in (264, 265) and geom is not null
    group by LocationID
),

centroids as (
    select
        location_id,
        st_transform(
            st_centroid(geometry),
            '{{ source_crs | replace("'", "''") }}',
            '{{ target_crs | replace("'", "''") }}',
            true
        ) as centroid
    from shapes
    where not st_isempty(geometry)
)

select
    row_number() over (order by z.LocationID)::integer as zone_key,
    z.LocationID::smallint as location_id,
    coalesce(nullif(nullif(trim(z.Zone), 'N/A'), ''), 'Unknown') as zone_name,
    case when z.LocationID = 265 then 'Outside of NYC'
         else coalesce(nullif(nullif(trim(z.Borough), 'N/A'), ''), 'Unknown') end as borough,
    coalesce(nullif(nullif(trim(z.service_zone), 'N/A'), ''), 'Unknown') as service_zone,
    z.LocationID in (1, 132, 138) as is_airport,
    z.LocationID in (264, 265) as is_special_zone,
    st_y(c.centroid) as centroid_lat,
    st_x(c.centroid) as centroid_lon
from {{ source('staging', 'stg_taxi_zone_lookup') }} as z
left join centroids as c on c.location_id = z.LocationID

union all

select -1, -1, 'Unknown', 'Unknown', 'Unknown', false, false, null, null
