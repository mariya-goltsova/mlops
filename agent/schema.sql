CREATE SCHEMA IF NOT EXISTS rag;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag.chunks (
    index_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    chunk_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    scope TEXT NOT NULL,
    tenant_id TEXT,
    status TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    embedding VECTOR(384) NOT NULL,
    PRIMARY KEY (index_id, document_id, version, chunk_id)
);

CREATE SCHEMA IF NOT EXISTS agent;
CREATE TABLE IF NOT EXISTS agent.requests (
    request_id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session TEXT NOT NULL,
    idem TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running',
    started TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(space_id,user_id,idem)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_running
    ON agent.requests(space_id,user_id,session) WHERE status='running';

CREATE TABLE IF NOT EXISTS agent.memories (
    memory_id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    memory_key TEXT NOT NULL,
    value TEXT,
    version INT NOT NULL DEFAULT 1,
    deleted BOOLEAN NOT NULL DEFAULT false,
    updated TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(space_id,user_id,memory_key)
);
CREATE TABLE IF NOT EXISTS agent.vectors (
    memory_id TEXT PRIMARY KEY REFERENCES agent.memories,
    version INT NOT NULL,
    embedding VECTOR(384) NOT NULL
);
CREATE TABLE IF NOT EXISTS agent.proposals (
    proposal_id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session TEXT NOT NULL,
    body JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    idem TEXT,
    ticket_id TEXT,
    UNIQUE(space_id,user_id,idem)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending
    ON agent.proposals(space_id,user_id,session) WHERE status='pending';
