-- Multilingual full-text search configuration (D-023): drop English and Portuguese stop words,
-- then keep lower-cased words without stemming so English and Portuguese chunks share one index.
CREATE TEXT SEARCH DICTIONARY public.english_stop (
    TEMPLATE = pg_catalog.simple,
    STOPWORDS = english,
    ACCEPT = false
);

CREATE TEXT SEARCH DICTIONARY public.portuguese_stop (
    TEMPLATE = pg_catalog.simple,
    STOPWORDS = portuguese,
    ACCEPT = false
);

CREATE TEXT SEARCH CONFIGURATION public.hybrid_search (
    COPY = pg_catalog.simple
);

ALTER TEXT SEARCH CONFIGURATION public.hybrid_search
    ALTER MAPPING FOR
        asciiword,
        word,
        numword,
        asciihword,
        hword,
        hword_part,
        hword_asciipart,
        hword_numpart
    WITH public.english_stop, public.portuguese_stop, pg_catalog.simple;

ALTER TABLE chunk DROP COLUMN tsv;
ALTER TABLE chunk ADD COLUMN tsv tsvector
    GENERATED ALWAYS AS (to_tsvector('public.hybrid_search'::regconfig, text)) STORED;

CREATE INDEX chunk_tsv_gin_idx ON chunk USING gin (tsv);
