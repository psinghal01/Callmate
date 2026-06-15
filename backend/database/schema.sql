-- PostgreSQL + pgvector schema for CallMate

CREATE EXTENSION IF NOT EXISTS vector;

-- ── Businesses ────────────────────────────────────────────────────────────────
CREATE TABLE businesses (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    persona_name    TEXT NOT NULL DEFAULT 'Mate',
    tone            TEXT NOT NULL DEFAULT 'warm, professional, calm',
    phone_number    TEXT UNIQUE,
    escalation_name  TEXT NOT NULL DEFAULT 'our team',
    plan             TEXT NOT NULL DEFAULT 'starter',
    whatsapp_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    auto_scoring     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Knowledge base ────────────────────────────────────────────────────────────
CREATE TABLE documents (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('pdf', 'url', 'text')),
    source_url  TEXT,
    status      TEXT NOT NULL DEFAULT 'processing' CHECK (status IN ('processing', 'ready', 'error')),
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- intfloat/multilingual-e5-large 1024-dimensional embeddings
CREATE TABLE chunks (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    content     TEXT NOT NULL,
    embedding   vector(1024),
    chunk_index INTEGER NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- HNSW index — works cleanly on empty tables without needing REINDEX
CREATE INDEX chunks_embedding_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX documents_business_idx ON documents (business_id, created_at DESC);
CREATE INDEX chunks_business_idx ON chunks (business_id);
CREATE INDEX chunks_document_idx ON chunks (document_id);

-- ── Calls ─────────────────────────────────────────────────────────────────────
CREATE TABLE conversations (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id      UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    call_sid         TEXT UNIQUE NOT NULL,
    caller_number    TEXT,
    direction        TEXT NOT NULL DEFAULT 'inbound' CHECK (direction IN ('inbound', 'outbound')),
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'escalated')),
    duration_seconds INTEGER,
    lead_score       INTEGER,
    lead_tier        TEXT CHECK (lead_tier IN ('hot', 'warm', 'cold')),
    followup_sent    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at         TIMESTAMPTZ
);

CREATE TABLE messages (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Escalations ───────────────────────────────────────────────────────────────
CREATE TABLE escalations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    business_id     UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    reason          TEXT,
    caller_number   TEXT,
    resolved        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Background RAG Evals ──────────────────────────────────────────────────────
CREATE TABLE evals (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id        UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    conversation_id    UUID REFERENCES conversations(id) ON DELETE CASCADE,
    query              TEXT NOT NULL,
    relevance_score    INTEGER NOT NULL CHECK (relevance_score BETWEEN 1 AND 5),
    groundedness_score INTEGER NOT NULL CHECK (groundedness_score BETWEEN 1 AND 5),
    reason             TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX conversations_business_idx ON conversations (business_id, created_at DESC);
CREATE INDEX messages_conversation_idx ON messages (conversation_id, created_at ASC);
CREATE INDEX escalations_business_idx ON escalations (business_id, resolved, created_at DESC);
CREATE INDEX evals_business_idx ON evals (business_id, created_at DESC);

-- ── Vector similarity search function ─────────────────────────────────────────
CREATE OR REPLACE FUNCTION match_chunks(
    query_embedding vector(1024),
    match_business_id UUID,
    match_count INTEGER DEFAULT 5,
    min_similarity FLOAT DEFAULT 0.5
)
RETURNS TABLE (content TEXT, similarity FLOAT)
LANGUAGE SQL STABLE AS $$
    SELECT
        content,
        1 - (embedding <=> query_embedding) AS similarity
    FROM chunks
    WHERE business_id = match_business_id
      AND 1 - (embedding <=> query_embedding) >= min_similarity
    ORDER BY embedding <=> query_embedding
    LIMIT match_count;
$$;

-- ── Seed: default business for development ────────────────────────────────────
INSERT INTO businesses (name, persona_name, tone, phone_number, escalation_name)
VALUES (
    'Prestige Real Estate',
    'Mate',
    'warm, professional, calm',
    '+61200000000',
    'one of our agents'
);
