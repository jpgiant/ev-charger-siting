-- Candidate sites: one street node per grid cell on residential-type streets,
-- plus car parks, supermarkets and libraries; inside London, away from existing chargers.
-- results.sites_map is rebuilt by `evsite optimise`
DROP VIEW IF EXISTS results.sites_map;
DROP TABLE IF EXISTS model.candidates;
CREATE TABLE model.candidates AS
WITH p AS (
    SELECT max(v) FILTER (WHERE k = 'spacing_m')::float8 AS spacing_m,
           max(v) FILTER (WHERE k = 'dedupe_m')::float8 AS dedupe_m,
           max(v) FILTER (WHERE k = 'snap_max_m')::float8 AS snap_max_m,
           string_to_array(max(v) FILTER (WHERE k = 'kinds'), ',') AS kinds,
           string_to_array(max(v) FILTER (WHERE k = 'street_highways'), ',') AS street_highways,
           max(v) FILTER (WHERE k = 'car_park_min_m2')::float8 AS car_park_min_m2,
           max(v) FILTER (WHERE k = 'car_park_min_capacity')::int AS car_park_min_capacity
    FROM model.params
),
london AS (
    SELECT ST_Union(geom) AS geom FROM ref.borough
),
street_nodes AS (
    SELECT n.id, n.geom
    FROM net.nodes n
    WHERE n.main AND EXISTS (
        SELECT 1 FROM net.edges e, p
        WHERE (e.source = n.id OR e.target = n.id) AND e.highway = ANY (p.street_highways)
    )
),
street AS (
    -- node closest to the centre of each grid cell
    SELECT DISTINCT ON (gx, gy)
           'street'::text AS kind, NULL::text AS name, NULL::text AS ref,
           id AS node_id, 0::float8 AS snap_m, geom
    FROM (
        SELECT s.*,
               round(ST_X(s.geom) / p.spacing_m) AS gx,
               round(ST_Y(s.geom) / p.spacing_m) AS gy,
               p.spacing_m
        FROM street_nodes s, p
    ) g
    ORDER BY gx, gy,
             ST_Distance(geom, ST_SetSRID(ST_MakePoint(gx * spacing_m, gy * spacing_m), 27700))
),
poi AS (
    SELECT o.kind, o.name, 'osm:' || o.osm_type || '/' || o.osm_id AS ref,
           n.id AS node_id, ST_Distance(o.geom, n.geom) AS snap_m, o.geom
    FROM raw.osm_pois o
    CROSS JOIN p
    CROSS JOIN LATERAL (
        SELECT id, geom FROM net.nodes WHERE main ORDER BY geom <-> o.geom LIMIT 1
    ) n
    -- car parks: public access, not on-street bays or private garages, and large enough
    WHERE o.kind <> 'car_park'
       OR (coalesce(o.tags ->> 'access', 'yes') IN ('yes', 'public', 'permissive', 'destination')
           AND coalesce(o.tags ->> 'parking', '') NOT IN ('street_side', 'lane', 'on_kerb',
                                                         'garage_boxes', 'carports')
           AND (o.area_m2 >= p.car_park_min_m2
                OR coalesce(NULLIF(regexp_replace(o.tags ->> 'capacity', '\D', '', 'g'), ''), '0')::int
                   >= p.car_park_min_capacity))
),
allc AS (
    SELECT * FROM street
    UNION ALL
    SELECT * FROM poi
)
SELECT row_number() OVER (ORDER BY a.kind, a.node_id)::int AS id, a.*
FROM allc a, p, london l
WHERE a.kind = ANY (p.kinds)
  AND a.snap_m <= p.snap_max_m
  AND ST_Intersects(l.geom, a.geom)
  AND NOT EXISTS (
      SELECT 1 FROM model.chargers c
      WHERE c.kind = 'ac' AND ST_DWithin(c.geom, a.geom, p.dedupe_m)
  );

ALTER TABLE model.candidates ADD PRIMARY KEY (id);
CREATE INDEX candidates_geom_idx ON model.candidates USING gist (geom);
CREATE INDEX candidates_node_idx ON model.candidates (node_id);
