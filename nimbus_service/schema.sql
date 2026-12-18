CREATE SCHEMA IF NOT EXISTS nimbus;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS nimbus.accounts (
    space_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    plan TEXT NOT NULL,
    region TEXT NOT NULL,
    storage_used_gib NUMERIC NOT NULL,
    storage_limit_gib NUMERIC NOT NULL,
    PRIMARY KEY (space_id, tenant_id)
);

CREATE TABLE IF NOT EXISTS nimbus.identities (
    space_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'operator')),
    PRIMARY KEY (space_id, user_id),
    UNIQUE (space_id, user_id, tenant_id),
    FOREIGN KEY (space_id, tenant_id)
        REFERENCES nimbus.accounts(space_id, tenant_id)
);

CREATE TABLE IF NOT EXISTS nimbus.service_statuses (
    space_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    region TEXT NOT NULL,
    status TEXT NOT NULL,
    incident_id TEXT,
    description TEXT,
    PRIMARY KEY (space_id, service_id, region)
);

CREATE TABLE IF NOT EXISTS nimbus.tickets (
    space_id TEXT NOT NULL,
    ticket_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (space_id, ticket_id),
    FOREIGN KEY (space_id, user_id, tenant_id)
        REFERENCES nimbus.identities(
            space_id, user_id, tenant_id
        )
);

ALTER TABLE nimbus.tickets
    ADD COLUMN IF NOT EXISTS idempotency_key TEXT;

ALTER TABLE nimbus.tickets
    ADD COLUMN IF NOT EXISTS request_hash TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS
    tickets_idempotency_idx
ON nimbus.tickets (
    space_id,
    user_id,
    idempotency_key
);