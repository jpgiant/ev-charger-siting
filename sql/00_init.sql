-- Extensions and schemas. Safe to run more than once.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgrouting;

CREATE SCHEMA IF NOT EXISTS raw;      -- source tables as published
CREATE SCHEMA IF NOT EXISTS ref;      -- boundaries
CREATE SCHEMA IF NOT EXISTS net;      -- walking graph
CREATE SCHEMA IF NOT EXISTS model;    -- demand, chargers, candidates, matrices
CREATE SCHEMA IF NOT EXISTS results;  -- runs, selected sites, coverage

CREATE TABLE IF NOT EXISTS results.run (
    run_id     serial PRIMARY KEY,
    params     jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.source_log (
    source       text NOT NULL,
    url          text,
    retrieved_at timestamptz NOT NULL DEFAULT now(),
    rows         integer,
    licence      text,
    note         text
);
