-- Network nodes holding an existing AC charger or a candidate, and an empty reach table.
DROP TABLE IF EXISTS model.site_nodes;
CREATE TABLE model.site_nodes AS
SELECT 'existing'::text AS site_type, id AS site_id, node_id, snap_m
FROM model.chargers
WHERE kind = 'ac' AND node_id IS NOT NULL
UNION ALL
SELECT 'candidate', id, node_id, snap_m
FROM model.candidates;
CREATE INDEX site_nodes_node_idx ON model.site_nodes (node_id);

DROP TABLE IF EXISTS model.node_reach;
CREATE TABLE model.node_reach (
    start_node bigint NOT NULL,
    node       bigint NOT NULL,
    seconds    float8 NOT NULL
);
