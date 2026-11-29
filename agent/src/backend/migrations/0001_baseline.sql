-- Pre-release FOGG baseline. LangGraph manages its own checkpoint tables.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE agent_chat_messages (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id TEXT NOT NULL,
    message_id TEXT NOT NULL CHECK (btrim(message_id) <> ''),
    message JSONB NOT NULL CHECK (
        jsonb_typeof(message) = 'object'
        AND jsonb_typeof(message->'type') = 'string'
        AND jsonb_typeof(message->'data') = 'object'
        AND message #>> '{data,id}' IS NOT NULL
        AND message #>> '{data,id}' = message_id
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (account_id, message_id)
);

CREATE INDEX agent_chat_messages_account_id_id_idx ON agent_chat_messages (account_id, id DESC);

CREATE TABLE agent_chat_migrations (
    migration_key TEXT PRIMARY KEY,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE agent_chat_migrated_users (
    account_id TEXT PRIMARY KEY,
    migrated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE agent_user_layout (
    account_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    layout_hash TEXT NOT NULL,
    layout JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE agent_user_tool_preferences (
    account_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    active BOOLEAN NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (account_id, tool_name)
);

CREATE TABLE agent_user_provider_credentials (
    account_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    ciphertext TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    legacy_encryption_owner TEXT,
    PRIMARY KEY (account_id, provider)
);

CREATE TABLE users (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    legacy_subject TEXT UNIQUE CHECK (btrim(legacy_subject) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_bio_details (
    account_id UUID PRIMARY KEY REFERENCES users(account_id) ON DELETE CASCADE,
    name TEXT CHECK (btrim(name) <> ''),
    gender TEXT CHECK (btrim(gender) <> ''),
    home_formatted_address TEXT CHECK (btrim(home_formatted_address) <> ''),
    home_country_code TEXT CHECK (home_country_code ~ '^[A-Z]{2}$'),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE immigration_statuses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    country_code TEXT NOT NULL CHECK (country_code ~ '^[A-Z]{2}$'),
    kind TEXT NOT NULL CHECK (kind IN ('citizenship', 'permanent_resident', 'visa')),
    valid_from DATE,
    valid_until DATE,
    label TEXT,
    CHECK (valid_until >= valid_from)
);

CREATE INDEX immigration_statuses_account_id_idx ON immigration_statuses (account_id);

CREATE TABLE user_summaries (
    account_id UUID PRIMARY KEY REFERENCES users(account_id) ON DELETE CASCADE,
    preference_summary TEXT CHECK (btrim(preference_summary) <> ''),
    trip_summary TEXT CHECK (btrim(trip_summary) <> ''),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_password_credentials (
    account_id UUID PRIMARY KEY REFERENCES users(account_id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE CHECK (email = lower(btrim(email)) AND email <> ''),
    password_salt BYTEA NOT NULL CHECK (octet_length(password_salt) = 16),
    password_hash BYTEA NOT NULL CHECK (octet_length(password_hash) = 32)
);

CREATE TABLE user_sessions (
    token_hash BYTEA PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX user_sessions_account_id_idx ON user_sessions (account_id);

CREATE TABLE extension_authorization_codes (
    code_hash BYTEA PRIMARY KEY CHECK (octet_length(code_hash) = 32),
    session_hash BYTEA NOT NULL REFERENCES user_sessions(token_hash) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX extension_auth_codes_session_idx ON extension_authorization_codes (session_hash);

CREATE TABLE extension_credentials (
    refresh_hash BYTEA PRIMARY KEY CHECK (octet_length(refresh_hash) = 32),
    access_hash BYTEA NOT NULL UNIQUE CHECK (octet_length(access_hash) = 32),
    family_id UUID NOT NULL,
    session_hash BYTEA NOT NULL REFERENCES user_sessions(token_hash) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    access_expires_at TIMESTAMPTZ NOT NULL,
    spent_at TIMESTAMPTZ
);

CREATE INDEX extension_credentials_session_idx ON extension_credentials (session_hash);
CREATE INDEX extension_credentials_family_idx ON extension_credentials (family_id);

CREATE TABLE account_identities (
    provider TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    PRIMARY KEY (provider, subject)
);

CREATE INDEX account_identities_account_id_idx ON account_identities (account_id);

CREATE TABLE trips (
    trip_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (btrim(name) <> ''),
    starts_on DATE,
    ends_on DATE,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'planned', 'booked', 'in_progress', 'completed')),
    head_itinerary_version_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ends_on >= starts_on)
);

CREATE INDEX trips_account_id_idx ON trips (account_id);

CREATE TABLE itinerary_versions (
    itinerary_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trip_id UUID NOT NULL REFERENCES trips(trip_id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    name TEXT CHECK (btrim(name) <> ''),
    status TEXT NOT NULL DEFAULT 'valid'
        CHECK (status IN ('valid', 'broken', 'superseded')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (trip_id, version_number),
    UNIQUE (trip_id, itinerary_version_id)
);

ALTER TABLE trips ADD CONSTRAINT trips_head_itinerary_version_fkey
    FOREIGN KEY (trip_id, head_itinerary_version_id)
    REFERENCES itinerary_versions (trip_id, itinerary_version_id)
    ON DELETE SET NULL (head_itinerary_version_id);

CREATE TABLE itinerary_version_steps (
    itinerary_version_id UUID NOT NULL
        REFERENCES itinerary_versions(itinerary_version_id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    kind TEXT NOT NULL CHECK (kind IN ('home', 'activity', 'route')),
    details JSONB NOT NULL CHECK (jsonb_typeof(details) = 'object'),
    PRIMARY KEY (itinerary_version_id, sequence)
);

-- Captures stay in the inbox even when a check fails. Queue scheduling state is
-- kept in its own adapter-owned table so this durable record stays queue-agnostic.
CREATE TABLE ideas (
    idea_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    capture_id UUID NOT NULL,
    capture JSONB NOT NULL CHECK (jsonb_typeof(capture) = 'object'),
    status TEXT NOT NULL DEFAULT 'quarantined'
        CHECK (status IN (
            'quarantined', 'checking', 'pending_enrichment', 'enriching', 'ready',
            'fail_check', 'enrichment_failed'
        )),
    source_context TEXT,
    check_result JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(check_result) = 'object'),
    enrichment_result JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(enrichment_result) = 'object'),
    failure_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (account_id, capture_id)
);

CREATE INDEX ideas_account_created_idx ON ideas (account_id, created_at DESC, idea_id DESC);
CREATE INDEX ideas_pending_status_idx ON ideas (status, updated_at)
    WHERE status IN ('quarantined', 'pending_enrichment');

CREATE TABLE idea_queue_jobs (
    job_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idea_id UUID NOT NULL REFERENCES ideas(idea_id) ON DELETE CASCADE,
    stage TEXT NOT NULL CHECK (stage IN ('check', 'enrich')),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (idea_id, stage)
);

CREATE INDEX idea_queue_jobs_available_idx ON idea_queue_jobs (available_at, created_at)
    WHERE status IN ('queued', 'running');

-- Retrieval indexes are derived references; authoritative idea/trip/preference content remains
-- in its owning tables. All rows and postings are account-scoped and cascade on account deletion.
CREATE TABLE retrieval_documents (
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    point_id TEXT NOT NULL CHECK (btrim(point_id) <> ''),
    search_text TEXT NOT NULL DEFAULT '',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata) = 'object'),
    document_length INTEGER NOT NULL DEFAULT 0 CHECK (document_length >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (account_id, point_id)
);

CREATE TABLE retrieval_terms (
    account_id UUID NOT NULL,
    point_id TEXT NOT NULL,
    term TEXT NOT NULL CHECK (term <> ''),
    term_frequency INTEGER NOT NULL CHECK (term_frequency > 0),
    PRIMARY KEY (account_id, point_id, term),
    FOREIGN KEY (account_id, point_id)
        REFERENCES retrieval_documents(account_id, point_id) ON DELETE CASCADE
);

CREATE INDEX retrieval_terms_account_term_idx
    ON retrieval_terms (account_id, term, point_id);

CREATE TABLE retrieval_vectors (
    account_id UUID NOT NULL,
    point_id TEXT NOT NULL,
    model_name TEXT NOT NULL CHECK (btrim(model_name) <> ''),
    num_dimensions INTEGER NOT NULL CHECK (num_dimensions > 0),
    embedding vector NOT NULL,
    PRIMARY KEY (account_id, point_id, model_name, num_dimensions),
    FOREIGN KEY (account_id, point_id)
        REFERENCES retrieval_documents(account_id, point_id) ON DELETE CASCADE,
    CHECK (vector_dims(embedding) = num_dimensions)
);

CREATE INDEX retrieval_vectors_account_model_idx
    ON retrieval_vectors (account_id, model_name, num_dimensions, point_id);
