-- Existing public chargers: OCM sites plus OSM stations not already in OCM,
-- merged within dedupe_m, split into home-style AC (<= max_kw) and rapid.
DROP TABLE IF EXISTS model.chargers;
CREATE TABLE model.chargers AS
WITH p AS (
    SELECT max(v) FILTER (WHERE k = 'max_kw')::float8 AS max_kw,
           max(v) FILTER (WHERE k = 'dedupe_m')::float8 AS dedupe_m
    FROM model.params
),
ocm AS (
    SELECT 'ocm:' || c.ocm_id AS ref,
           c.title AS name,
           coalesce(c.number_of_points::int, k.sockets, 1) AS points,
           k.has_ac,
           c.geom
    FROM raw.ocm_chargers c
    CROSS JOIN p
    CROSS JOIN LATERAL (
        -- per connection: AC when PowerKW <= max_kw, or level 1/2 when power is missing
        SELECT bool_or(coalesce((x ->> 'PowerKW')::float8 <= p.max_kw,
                                (x ->> 'LevelID')::int IN (1, 2))) AS has_ac,
               sum(coalesce((x ->> 'Quantity')::int, 1))::int AS sockets
        FROM jsonb_array_elements(c.connections) x
    ) k
    -- OCM status: 100 not operational, 150 planned, 200/210 removed
    -- OCM usage: 2, 3, 6 private or staff only
    WHERE coalesce(c.status_type_id, 0) NOT IN (100, 150, 200, 210)
      AND coalesce(c.usage_type_id, 0) NOT IN (2, 3, 6)
),
osm AS (
    SELECT 'osm:' || o.osm_type || '/' || o.osm_id AS ref,
           o.name,
           coalesce(NULLIF(regexp_replace(o.tags ->> 'capacity', '\D', '', 'g'), '')::int, 1) AS points,
           -- rapid only when tagged with DC sockets and no AC socket
           NOT ((o.tags ? 'socket:type2_combo' OR o.tags ? 'socket:chademo')
                AND NOT (o.tags ? 'socket:type2' OR o.tags ? 'socket:type1')) AS has_ac,
           o.geom
    FROM raw.osm_chargers o, p
    WHERE coalesce(o.tags ->> 'access', 'yes') NOT IN ('private', 'no')
      AND NOT EXISTS (
          SELECT 1 FROM raw.ocm_chargers c WHERE ST_DWithin(o.geom, c.geom, p.dedupe_m)
      )
),
allc AS (
    -- unknown power counts as AC: most London listings without power are lamp-post chargers
    SELECT ref, name, points, CASE WHEN has_ac IS FALSE THEN 'rapid' ELSE 'ac' END AS kind, geom
    FROM ocm
    UNION ALL
    SELECT ref, name, points, CASE WHEN has_ac IS FALSE THEN 'rapid' ELSE 'ac' END, geom
    FROM osm
),
cl AS (
    SELECT allc.*,
           ST_ClusterDBSCAN(geom, eps := (SELECT dedupe_m FROM p), minpoints := 1)
             OVER (PARTITION BY kind) AS cid
    FROM allc
)
SELECT row_number() OVER (ORDER BY kind, cid)::int AS id,
       kind,
       (array_agg(name ORDER BY name) FILTER (WHERE name IS NOT NULL))[1] AS name,
       sum(points)::int AS points,
       count(*)::int AS records,
       array_agg(ref ORDER BY ref) AS refs,
       ST_Centroid(ST_Collect(geom))::geometry(Point, 27700) AS geom
FROM cl
GROUP BY kind, cid;

-- nearest main-network node
ALTER TABLE model.chargers ADD COLUMN node_id bigint, ADD COLUMN snap_m float8,
    ADD COLUMN in_london boolean;
UPDATE model.chargers c
SET node_id = n.id, snap_m = ST_Distance(c.geom, n.geom)
FROM model.chargers c2
CROSS JOIN LATERAL (
    SELECT id, geom FROM net.nodes WHERE main ORDER BY geom <-> c2.geom LIMIT 1
) n
WHERE c.id = c2.id;
UPDATE model.chargers c
SET in_london = EXISTS (SELECT 1 FROM ref.borough b WHERE ST_Intersects(b.geom, c.geom));

ALTER TABLE model.chargers ADD PRIMARY KEY (id);
CREATE INDEX chargers_geom_idx ON model.chargers USING gist (geom);
