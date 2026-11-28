-- Retrieval store for the RAG demo: one row per public tender, with its embedding and a Portuguese full-text index.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS editais_rag (
  id             text PRIMARY KEY,
  orgao          text,
  municipio      text,
  uf             char(2),
  valor_estimado numeric,
  publicado_em   date,
  url            text,
  objeto         text NOT NULL,
  embedding      vector(768) NOT NULL,
  fts            tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', objeto)) STORED
);

CREATE INDEX IF NOT EXISTS editais_rag_embedding_idx ON editais_rag USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS editais_rag_fts_idx ON editais_rag USING gin (fts);
