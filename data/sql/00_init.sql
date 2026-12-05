-- Enable vector similarity search
CREATE EXTENSION IF NOT EXISTS vector;

-- Clinical data
CREATE SCHEMA IF NOT EXISTS clinical;

-- RAG knowledge base
CREATE SCHEMA IF NOT EXISTS knowledge;

-- Application data
CREATE SCHEMA IF NOT EXISTS app;