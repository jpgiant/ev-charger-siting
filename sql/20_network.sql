-- Indexes, connected components and OA centroid snapping for the walk graph.
ALTER TABLE net.edges ADD PRIMARY KEY (id);
ALTER TABLE net.nodes ADD PRIMARY KEY (id);
CREATE INDEX edges_source_idx ON net.edges (source);
CREATE INDEX edges_target_idx ON net.edges (target);
CREATE INDEX edges_geom_idx ON net.edges USING gist (geom);

-- component per node; the largest one is the routable network
ALTER TABLE net.nodes ADD COLUMN component bigint, ADD COLUMN main boolean;
UPDATE net.nodes n
SET component = c.component
FROM pgr_connectedComponents('SELECT id, source, target, cost, reverse_cost FROM net.edges') c
WHERE n.id = c.node;
UPDATE net.nodes
SET main = component = (
    SELECT component FROM net.nodes GROUP BY component ORDER BY count(*) DESC LIMIT 1
);
CREATE INDEX nodes_main_geom_idx ON net.nodes USING gist (geom) WHERE main;
ANALYZE net.nodes;
ANALYZE net.edges;

-- nearest main-network node to each OA population-weighted centroid
DROP TABLE IF EXISTS net.oa_snap;
CREATE TABLE net.oa_snap AS
SELECT p.oa21cd, n.id AS node_id, ST_Distance(p.geom, n.geom) AS snap_m
FROM ref.oa_pwc p
CROSS JOIN LATERAL (
    SELECT id, geom FROM net.nodes WHERE main ORDER BY geom <-> p.geom LIMIT 1
) n;
ALTER TABLE net.oa_snap ADD PRIMARY KEY (oa21cd);
