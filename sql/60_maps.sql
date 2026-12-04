-- Map layers for QGIS and the web, for the run named in results.map_run.
-- Plain tables (not views) so rebuilding model.* never trips over dependants.

-- OA polygons with today's access and the sites that newly cover them
DROP TABLE IF EXISTS results.map_oa;
CREATE TABLE results.map_oa AS
SELECT o.oa21cd, o.lsoa21cd, o.lad_code AS borough_code,
       a.households, a.car_hh, round(a.demand::numeric, 1) AS demand,
       round(a.ev_now::numeric, 1) AS ev_now,
       round((a.nearest_s / 60)::numeric, 1) AS nearest_min,   -- null: none within 10 min
       CASE
           WHEN a.nearest_s <= 180 THEN '1 up to 3 min'
           WHEN a.nearest_s <= 300 THEN '2 3 to 5 min'
           WHEN a.nearest_s <= 600 THEN '3 5 to 10 min'
           ELSE '4 over 10 min'
       END AS walk_class,
       a.covered,
       g.candidate_id IS NOT NULL AS new_cover,
       s.rank AS new_site_rank,
       o.geom
FROM ref.oa o
JOIN results.oa_access a USING (oa21cd)
LEFT JOIN results.oa_gain g ON g.oa21cd = o.oa21cd AND g.run_id = (SELECT run_id FROM results.map_run)
LEFT JOIN results.sites s ON s.run_id = g.run_id AND s.candidate_id = g.candidate_id;
ALTER TABLE results.map_oa ADD PRIMARY KEY (oa21cd);
CREATE INDEX map_oa_geom_idx ON results.map_oa USING gist (geom);

-- chosen sites with borough and rank within it
DROP TABLE IF EXISTS results.map_sites;
CREATE TABLE results.map_sites AS
SELECT s.rank, s.candidate_id, c.kind,
       coalesce(c.name, st.name, 'Unnamed')
           || ' (' || replace(c.kind, '_', ' ') || ')' AS name,
       round(s.added_demand::numeric) AS added_demand,
       round(s.cum_demand::numeric) AS cum_demand,
       b.code AS borough_code, b.name AS borough,
       row_number() OVER (PARTITION BY b.code ORDER BY s.rank) AS rank_in_borough,
       c.geom
FROM results.sites s
JOIN model.candidates c ON c.id = s.candidate_id
-- nearest named street, for sites without their own name
LEFT JOIN LATERAL (
    SELECT e.name FROM net.edges e
    WHERE e.name IS NOT NULL
    ORDER BY e.geom <-> c.geom
    LIMIT 1
) st ON true
LEFT JOIN LATERAL (
    SELECT code, name FROM ref.borough b WHERE ST_Intersects(b.geom, c.geom) LIMIT 1
) b ON true
WHERE s.run_id = (SELECT run_id FROM results.map_run);
ALTER TABLE results.map_sites ADD PRIMARY KEY (rank);
CREATE INDEX map_sites_geom_idx ON results.map_sites USING gist (geom);

-- existing AC and rapid sites inside London
DROP TABLE IF EXISTS results.map_chargers;
CREATE TABLE results.map_chargers AS
SELECT id, kind, points, geom
FROM model.chargers
WHERE in_london;
ALTER TABLE results.map_chargers ADD PRIMARY KEY (id);
CREATE INDEX map_chargers_geom_idx ON results.map_chargers USING gist (geom);

-- borough totals before and after; one atlas page each
DROP TABLE IF EXISTS results.map_borough;
CREATE TABLE results.map_borough AS
WITH oa AS (
    SELECT borough_code,
           sum(demand) AS demand,
           sum(demand) FILTER (WHERE covered) AS before,
           sum(demand) FILTER (WHERE new_cover AND NOT covered) AS added
    FROM results.map_oa
    GROUP BY borough_code
)
SELECT b.code, b.name,
       round(oa.demand) AS demand,
       round(100 * coalesce(oa.before, 0) / NULLIF(oa.demand, 0), 1) AS pct_before,
       round(coalesce(oa.added, 0)) AS added,
       round(100 * (coalesce(oa.before, 0) + coalesce(oa.added, 0)) / NULLIF(oa.demand, 0), 1)
           AS pct_after,
       (SELECT count(*) FROM results.map_sites s WHERE s.borough_code = b.code) AS new_sites,
       (SELECT count(*) FROM results.map_chargers c
         WHERE c.kind = 'ac' AND ST_Intersects(b.geom, c.geom)) AS ac_sites,
       b.geom
FROM ref.borough b
LEFT JOIN oa ON oa.borough_code = b.code;
ALTER TABLE results.map_borough ADD PRIMARY KEY (code);
CREATE INDEX map_borough_geom_idx ON results.map_borough USING gist (geom);
