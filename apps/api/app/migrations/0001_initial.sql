CREATE TABLE visitor (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ip_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE tenant (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug text NOT NULL UNIQUE,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('showcase', 'sandbox')),
    default_locale text NOT NULL,
    modules jsonb NOT NULL DEFAULT '{}'::jsonb,
    public_key text NOT NULL UNIQUE,
    allowed_origins text[] NOT NULL DEFAULT '{}',
    llm_profile jsonb,
    owner_visitor_id uuid REFERENCES visitor(id) ON DELETE SET NULL,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (kind <> 'sandbox' OR expires_at IS NOT NULL)
);

CREATE TABLE document (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    title text NOT NULL,
    source_type text NOT NULL CHECK (source_type IN ('pdf')),
    source_url text,
    revision text,
    effective_date date,
    sha256 text NOT NULL,
    page_count int,
    char_count int,
    language text,
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'processing', 'ready', 'failed')
    ),
    failure_reason text,
    file_path text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, tenant_id)
);

CREATE TABLE chunk (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    document_id uuid NOT NULL,
    page int NOT NULL CHECK (page >= 1),
    ordinal int NOT NULL,
    text text NOT NULL,
    tsv tsvector,
    embedding vector({{EMBED_DIM}}),
    embedding_model text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, tenant_id) REFERENCES document(id, tenant_id) ON DELETE CASCADE
);

CREATE TABLE conversation (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    visitor_id uuid NOT NULL REFERENCES visitor(id) ON DELETE CASCADE,
    channel text NOT NULL CHECK (channel IN ('web_widget')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, tenant_id)
);

CREATE TABLE message (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    text text NOT NULL,
    outcome text CHECK (
        outcome IN (
            'answered',
            'partially_verified',
            'refused_no_evidence',
            'refused_unverified',
            'limit_reached',
            'error'
        )
    ),
    language text,
    statements jsonb,
    sources jsonb,
    retrieved jsonb,
    provider_slot text,
    model text,
    tokens_in int,
    tokens_out int,
    cost_usd numeric,
    latency_ms int,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (conversation_id, tenant_id) REFERENCES conversation(id, tenant_id) ON DELETE CASCADE
);

CREATE TABLE usage_counter (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scope text NOT NULL,
    key text NOT NULL,
    window_start timestamptz NOT NULL,
    count int NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (scope, key, window_start)
);

CREATE TABLE block_log (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    reason text NOT NULL,
    scope text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE visitor TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE tenant TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE document TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE chunk TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE conversation TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE message TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE usage_counter TO app, maintenance;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE block_log TO app, maintenance;
