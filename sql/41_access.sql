-- OA-to-site walk times, today's access per OA, and candidate coverage of uncovered OAs.
-- Total time = OA snap + network time + site snap, walking at walk_speed.
CREATE INDEX node_reach_start_idx ON model.node_reach (start_node);

DROP TABLE IF EXISTS model.oa_reach;
CREATE TABLE model.oa_reach AS
WITH p AS (
    SELECT max(v) FILTER (WHERE k = 'walk_speed')::float8 AS speed,
           max(v) FILTER (WHERE k = 'max_s')::float8 AS max_s
    FROM model.params
)
SELECT d.oa21cd, s.site_type, s.site_id,
       d.snap_m / p.speed + r.seconds + s.snap_m / p.speed AS seconds
FROM model.demand d
JOIN model.node_reach r ON r.start_node = d.node_id
JOIN model.site_nodes s ON s.node_id = r.node
CROSS JOIN p
WHERE d.snap_m / p.speed + r.seconds + s.snap_m / p.speed <= p.max_s;
CREATE INDEX oa_reach_oa_idx ON model.oa_reach (oa21cd);
CREATE INDEX oa_reach_site_idx ON model.oa_reach (site_type, site_id);

-- today's access: nearest existing AC charger and count within the headline limit
DROP TABLE IF EXISTS results.oa_access;
CREATE TABLE results.oa_access AS
WITH p AS (
    SELECT max(v) FILTER (WHERE k = 'headline_s')::float8 AS headline_s FROM model.params
),
ex AS (
    SELECT r.oa21cd,
           min(r.seconds) AS nearest_s,
           count(*) FILTER (WHERE r.seconds <= p.headline_s) AS n_headline
    FROM model.oa_reach r, p
    WHERE r.site_type = 'existing'
    GROUP BY r.oa21cd
)
SELECT d.oa21cd, d.lsoa21cd, d.lad_code, d.households, d.car_hh, d.demand, d.ev_now,
       ex.nearest_s,                              -- null: none within the longest limit
       coalesce(ex.n_headline, 0) AS n_headline,
       coalesce(ex.nearest_s <= p.headline_s, false) AS covered,
       d.geom
FROM model.demand d
CROSS JOIN p
LEFT JOIN ex USING (oa21cd);
ALTER TABLE results.oa_access ADD PRIMARY KEY (oa21cd);

-- candidate sites that would reach OAs not covered today, within the headline limit
DROP TABLE IF EXISTS model.coverage;
CREATE TABLE model.coverage AS
SELECT r.site_id AS candidate_id, r.oa21cd, r.seconds
FROM model.oa_reach r
JOIN results.oa_access a USING (oa21cd)
CROSS JOIN (SELECT max(v) FILTER (WHERE k = 'headline_s')::float8 AS headline_s FROM model.params) p
WHERE r.site_type = 'candidate' AND r.seconds <= p.headline_s AND NOT a.covered AND a.demand > 0;
CREATE INDEX coverage_cand_idx ON model.coverage (candidate_id);
