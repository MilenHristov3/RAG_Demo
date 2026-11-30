-- ============================================================
-- EU Regulation RAG — database schema (roadmap step 7)
--
-- Create it with:   python -m src.storage.init_db
-- Safe to run again: every statement is IF NOT EXISTS.
--
-- documents          one row per source document (from <stem>.meta.json)
--   elements         chapters' articles / annexes / sections (from <stem>.structure.json)
--   chunks           retrieval units (from <stem>.chunks.jsonl and
--                    <stem>.langchain.chunks.jsonl), with citation fields
--     chunk_embeddings  one vector per chunk per embedding model
--                       (from <stem>.embeddings.jsonl)
--
-- Deleting a document deletes everything under it (ON DELETE CASCADE).
-- ============================================================

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    doc_id            TEXT PRIMARY KEY,          -- e.g. 'aiact'
    source_stem       TEXT NOT NULL UNIQUE,      -- file name without extension
    title             TEXT,
    celex             TEXT,
    eli               TEXT,
    language          TEXT,
    publication_date  TEXT,                      -- as written in .meta.json
    source            TEXT,
    source_url        TEXT,
    source_type       TEXT,                      -- regulation, manual, ...
    structure_type    TEXT,                      -- legal | generic
    metadata          JSONB NOT NULL DEFAULT '{}'::jsonb,
    loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS elements (
    element_id      TEXT PRIMARY KEY,            -- e.g. 'aiact:art5', 'aiact:annex3'
    doc_id          TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    position        INTEGER NOT NULL,            -- order in the document
    element_type    TEXT NOT NULL,               -- article | annex | section
    number          TEXT,                        -- '5', 'III'
    title           TEXT,
    chapter_number  TEXT,
    chapter_title   TEXT,
    section_path    TEXT[],                      -- generic documents: heading path
    data            JSONB NOT NULL               -- the full parsed element, incl. blocks
);

CREATE INDEX IF NOT EXISTS elements_doc_idx ON elements (doc_id, position);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id        TEXT PRIMARY KEY,            -- e.g. 'aiact:art5#2', 'aiact:lc#17'
    doc_id          TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    -- NULL for 'langchain' pipeline chunks, which have no legal element.
    element_id      TEXT REFERENCES elements(element_id) ON DELETE CASCADE,
    pipeline        TEXT NOT NULL,               -- native | langchain
    position        INTEGER NOT NULL,            -- order within its file
    element_type    TEXT,
    element_number  TEXT,
    element_title   TEXT,
    chapter_number  TEXT,
    chapter_title   TEXT,
    section_path    TEXT[],
    block_ids       TEXT[],
    text            TEXT NOT NULL,
    text_sha1       TEXT NOT NULL,               -- detects stale embeddings
    -- Keyword (full-text) search, kept up to date by PostgreSQL itself.
    text_search     TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);

CREATE INDEX IF NOT EXISTS chunks_doc_pipeline_idx ON chunks (doc_id, pipeline);
CREATE INDEX IF NOT EXISTS chunks_text_search_idx ON chunks USING gin (text_search);

-- The vector size is fixed by the embedding model: bge-m3 = 1024.
-- A model with a different size needs its own table (or this one
-- recreated); the loader stops with a clear message on a mismatch.
CREATE TABLE IF NOT EXISTS chunk_embeddings (
    chunk_id    TEXT NOT NULL REFERENCES chunks(chunk_id) ON DELETE CASCADE,
    model       TEXT NOT NULL,                   -- e.g. 'bge-m3'
    provider    TEXT NOT NULL,                   -- e.g. 'ollama'
    embedding   vector(1024) NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (chunk_id, model)
);

-- Approximate nearest-neighbour index for cosine similarity search.
CREATE INDEX IF NOT EXISTS chunk_embeddings_hnsw_idx
    ON chunk_embeddings USING hnsw (embedding vector_cosine_ops);
