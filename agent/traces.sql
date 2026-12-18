CREATE SCHEMA IF NOT EXISTS agent;
CREATE TABLE IF NOT EXISTS agent.traces (
    id text PRIMARY KEY, created timestamptz DEFAULT now(), data jsonb NOT NULL
);
