-- Output tables for optimisation runs; rows are appended per run.
CREATE TABLE IF NOT EXISTS results.sites (
    run_id       integer NOT NULL REFERENCES results.run (run_id) ON DELETE CASCADE,
    rank         integer NOT NULL,
    candidate_id integer NOT NULL,
    added_demand float8 NOT NULL,
    cum_demand   float8 NOT NULL,
    PRIMARY KEY (run_id, rank)
);

CREATE TABLE IF NOT EXISTS results.oa_gain (
    run_id       integer NOT NULL REFERENCES results.run (run_id) ON DELETE CASCADE,
    oa21cd       text NOT NULL,
    candidate_id integer NOT NULL,
    PRIMARY KEY (run_id, oa21cd)
);

-- chosen sites with location and type, for maps
CREATE OR REPLACE VIEW results.sites_map AS
SELECT s.run_id, r.params ->> 'method' AS method, (r.params ->> 'minutes')::int AS minutes,
       s.rank, s.candidate_id, c.kind, c.name, s.added_demand, s.cum_demand, c.geom
FROM results.sites s
JOIN results.run r USING (run_id)
JOIN model.candidates c ON c.id = s.candidate_id;
