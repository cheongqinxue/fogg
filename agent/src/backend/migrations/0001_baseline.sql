-- Pre-release FOGG baseline. LangGraph manages its own checkpoint tables.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgmq;

SELECT pgmq.create('ideas_ingestion');
SELECT pgmq.create('memory_indexing');
SELECT pgmq.create('itinerary_indexing');

CREATE TABLE agent_chat_messages (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id UUID NOT NULL,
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

COMMENT ON TABLE agent_chat_messages IS
    'Durable archive of complete LangChain messages, scoped to an account and ordered by database ID.';
COMMENT ON COLUMN agent_chat_messages.id IS 'Database-generated ordering and pagination key.';
COMMENT ON COLUMN agent_chat_messages.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN agent_chat_messages.message_id IS 'Stable LangChain message identifier, unique within the account.';
COMMENT ON COLUMN agent_chat_messages.message IS 'Complete serialized LangChain message payload, including type and data.';
COMMENT ON COLUMN agent_chat_messages.created_at IS 'Time the message was archived.';

CREATE INDEX agent_chat_messages_account_id_id_idx ON agent_chat_messages (account_id, id DESC);

CREATE TABLE agent_chat_migrations (
    migration_key TEXT PRIMARY KEY,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

COMMENT ON TABLE agent_chat_migrations IS
    'Idempotency ledger for one-off migrations of legacy chat data.';
COMMENT ON COLUMN agent_chat_migrations.migration_key IS 'Unique name of a completed chat data migration.';
COMMENT ON COLUMN agent_chat_migrations.completed_at IS 'Time the migration was recorded as complete.';

CREATE TABLE agent_chat_migrated_users (
    account_id TEXT PRIMARY KEY,
    migrated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

COMMENT ON TABLE agent_chat_migrated_users IS
    'Tracks legacy account identifiers whose chat history has been migrated.';
COMMENT ON COLUMN agent_chat_migrated_users.account_id IS 'Legacy account identifier recorded by the migration process.';
COMMENT ON COLUMN agent_chat_migrated_users.migrated_at IS 'Time the account migration was recorded as complete.';

CREATE TABLE agent_user_layout (
    account_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    layout_hash TEXT NOT NULL,
    layout JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE agent_user_layout IS
    'Current saved map and workspace layout document for each account.';
COMMENT ON COLUMN agent_user_layout.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN agent_user_layout.revision IS 'Client/server layout revision used for conflict detection.';
COMMENT ON COLUMN agent_user_layout.layout_hash IS 'Hash of the canonical layout document.';
COMMENT ON COLUMN agent_user_layout.layout IS 'Layout document stored as JSON.';
COMMENT ON COLUMN agent_user_layout.updated_at IS 'Time the layout was last updated.';

CREATE TABLE agent_user_tool_preferences (
    account_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    active BOOLEAN NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (account_id, tool_name)
);

COMMENT ON TABLE agent_user_tool_preferences IS
    'Per-account activation preference for each agent tool.';
COMMENT ON COLUMN agent_user_tool_preferences.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN agent_user_tool_preferences.tool_name IS 'Stable registered tool name.';
COMMENT ON COLUMN agent_user_tool_preferences.active IS 'Whether the account has enabled this tool.';
COMMENT ON COLUMN agent_user_tool_preferences.updated_at IS 'Time the preference was last changed.';

CREATE TABLE agent_user_provider_credentials (
    account_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    ciphertext TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    legacy_encryption_owner TEXT,
    PRIMARY KEY (account_id, provider)
);

COMMENT ON TABLE agent_user_provider_credentials IS
    'Encrypted provider credentials configured by an account.';
COMMENT ON COLUMN agent_user_provider_credentials.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN agent_user_provider_credentials.provider IS 'Provider key identifying the credential integration.';
COMMENT ON COLUMN agent_user_provider_credentials.ciphertext IS 'Encrypted credential value; plaintext secrets must not be stored here.';
COMMENT ON COLUMN agent_user_provider_credentials.updated_at IS 'Time the encrypted credential was last replaced.';
COMMENT ON COLUMN agent_user_provider_credentials.legacy_encryption_owner IS 'Legacy encryption ownership metadata retained for migration compatibility.';

CREATE TABLE users (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    legacy_subject TEXT UNIQUE CHECK (btrim(legacy_subject) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE users IS
    'FOGG accounts, independent of the external identity provider used to authenticate them.';
COMMENT ON COLUMN users.account_id IS 'Stable FOGG account identifier.';
COMMENT ON COLUMN users.legacy_subject IS 'Optional legacy external identity subject retained during identity migration.';
COMMENT ON COLUMN users.created_at IS 'Time the FOGG account was created.';

ALTER TABLE agent_chat_messages ADD CONSTRAINT agent_chat_messages_account_fkey
    FOREIGN KEY (account_id) REFERENCES users(account_id) ON DELETE CASCADE;

CREATE TABLE user_bio_details (
    account_id UUID PRIMARY KEY REFERENCES users(account_id) ON DELETE CASCADE,
    name TEXT CHECK (btrim(name) <> ''),
    gender TEXT CHECK (btrim(gender) <> ''),
    home_formatted_address TEXT CHECK (btrim(home_formatted_address) <> ''),
    home_country_code TEXT CHECK (home_country_code ~ '^[A-Z]{2}$'),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE user_bio_details IS
    'Optional personal and home-location details used to personalize travel assistance.';
COMMENT ON COLUMN user_bio_details.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN user_bio_details.name IS 'User-provided name.';
COMMENT ON COLUMN user_bio_details.gender IS 'Optional user-provided gender.';
COMMENT ON COLUMN user_bio_details.home_formatted_address IS 'User-provided formatted home address.';
COMMENT ON COLUMN user_bio_details.home_country_code IS 'Home country as an uppercase ISO 3166-1 alpha-2 code.';
COMMENT ON COLUMN user_bio_details.updated_at IS 'Time the profile details were last updated.';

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

COMMENT ON TABLE immigration_statuses IS
    'Countries where an account holder has citizenship, permanent residence, or a visa status.';
COMMENT ON COLUMN immigration_statuses.id IS 'Database-generated status record identifier.';
COMMENT ON COLUMN immigration_statuses.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN immigration_statuses.country_code IS 'Country as an uppercase ISO 3166-1 alpha-2 code.';
COMMENT ON COLUMN immigration_statuses.kind IS 'Status category: citizenship, permanent_resident, or visa.';
COMMENT ON COLUMN immigration_statuses.valid_from IS 'First date the status is valid, when known.';
COMMENT ON COLUMN immigration_statuses.valid_until IS 'Last date the status is valid, when known.';
COMMENT ON COLUMN immigration_statuses.label IS 'Optional user-provided description of the status.';

CREATE INDEX immigration_statuses_account_id_idx ON immigration_statuses (account_id);

CREATE TABLE user_summaries (
    account_id UUID PRIMARY KEY REFERENCES users(account_id) ON DELETE CASCADE,
    preference_summary TEXT CHECK (btrim(preference_summary) <> ''),
    trip_summary TEXT CHECK (btrim(trip_summary) <> ''),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE user_summaries IS
    'Account-level summaries used to personalize agent context.';
COMMENT ON COLUMN user_summaries.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN user_summaries.preference_summary IS 'Current concise summary of the account holder preferences.';
COMMENT ON COLUMN user_summaries.trip_summary IS 'Current concise summary of trips and travel history.';
COMMENT ON COLUMN user_summaries.updated_at IS 'Time either summary was last updated.';

CREATE TABLE user_password_credentials (
    account_id UUID PRIMARY KEY REFERENCES users(account_id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE CHECK (email = lower(btrim(email)) AND email <> ''),
    password_salt BYTEA NOT NULL CHECK (octet_length(password_salt) = 16),
    password_hash BYTEA NOT NULL CHECK (octet_length(password_hash) = 32)
);

COMMENT ON TABLE user_password_credentials IS
    'Email sign-in credentials stored as a salted password hash.';
COMMENT ON COLUMN user_password_credentials.account_id IS 'FOGG account authenticated by these credentials.';
COMMENT ON COLUMN user_password_credentials.email IS 'Unique normalized lowercase sign-in email address.';
COMMENT ON COLUMN user_password_credentials.password_salt IS 'Random salt used when deriving the stored password hash.';
COMMENT ON COLUMN user_password_credentials.password_hash IS 'Derived password hash; the original password is never stored.';

CREATE TABLE user_sessions (
    token_hash BYTEA PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL
);

COMMENT ON TABLE user_sessions IS
    'Hashed web session tokens and their account ownership and expiry.';
COMMENT ON COLUMN user_sessions.token_hash IS 'Hash of the opaque bearer session token; the raw token is not stored.';
COMMENT ON COLUMN user_sessions.account_id IS 'Authenticated FOGG account.';
COMMENT ON COLUMN user_sessions.expires_at IS 'Time after which the session token is invalid.';

CREATE INDEX user_sessions_account_id_idx ON user_sessions (account_id);

CREATE TABLE extension_authorization_codes (
    code_hash BYTEA PRIMARY KEY CHECK (octet_length(code_hash) = 32),
    session_hash BYTEA NOT NULL REFERENCES user_sessions(token_hash) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

COMMENT ON TABLE extension_authorization_codes IS
    'Short-lived, single-use authorization codes issued to registered browser extensions.';
COMMENT ON COLUMN extension_authorization_codes.code_hash IS 'Hash of the one-time authorization code.';
COMMENT ON COLUMN extension_authorization_codes.session_hash IS 'Web session required to redeem this authorization code.';
COMMENT ON COLUMN extension_authorization_codes.client_id IS 'Registered extension client identifier.';
COMMENT ON COLUMN extension_authorization_codes.redirect_uri IS 'Registered extension callback URI.';
COMMENT ON COLUMN extension_authorization_codes.code_challenge IS 'PKCE S256 challenge required for code redemption.';
COMMENT ON COLUMN extension_authorization_codes.expires_at IS 'Time after which the authorization code cannot be redeemed.';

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

COMMENT ON TABLE extension_credentials IS
    'Hashed rotating access and refresh credentials for browser extension sessions.';
COMMENT ON COLUMN extension_credentials.refresh_hash IS 'Hash of the current refresh token.';
COMMENT ON COLUMN extension_credentials.access_hash IS 'Hash of the associated access token.';
COMMENT ON COLUMN extension_credentials.family_id IS 'Identifier shared by rotated tokens in one credential family.';
COMMENT ON COLUMN extension_credentials.session_hash IS 'Web session from which the extension credential family was authorized.';
COMMENT ON COLUMN extension_credentials.client_id IS 'Registered extension client identifier.';
COMMENT ON COLUMN extension_credentials.access_expires_at IS 'Expiry time for the associated access token.';
COMMENT ON COLUMN extension_credentials.spent_at IS 'Time the refresh token was consumed during rotation, if applicable.';

CREATE INDEX extension_credentials_session_idx ON extension_credentials (session_hash);
CREATE INDEX extension_credentials_family_idx ON extension_credentials (family_id);

CREATE TABLE account_identities (
    provider TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    PRIMARY KEY (provider, subject)
);

COMMENT ON TABLE account_identities IS
    'Mapping from an external identity provider subject to a FOGG account.';
COMMENT ON COLUMN account_identities.provider IS 'Identity provider issuer or stable provider key.';
COMMENT ON COLUMN account_identities.subject IS 'Subject identifier assigned by that identity provider.';
COMMENT ON COLUMN account_identities.account_id IS 'FOGG account associated with the external identity.';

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
    CHECK (ends_on >= starts_on),
    UNIQUE (account_id, trip_id)
);

COMMENT ON TABLE trips IS
    'Account-owned travel plans with dates, lifecycle status, and a selected itinerary version.';
COMMENT ON COLUMN trips.trip_id IS 'Stable trip identifier.';
COMMENT ON COLUMN trips.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN trips.name IS 'User-facing trip name.';
COMMENT ON COLUMN trips.starts_on IS 'Planned trip start date, when known.';
COMMENT ON COLUMN trips.ends_on IS 'Planned trip end date, when known.';
COMMENT ON COLUMN trips.status IS 'Trip lifecycle status: draft, planned, booked, in_progress, or completed.';
COMMENT ON COLUMN trips.head_itinerary_version_id IS 'Currently selected itinerary version for the trip, when any.';
COMMENT ON COLUMN trips.created_at IS 'Time the trip was created.';
COMMENT ON COLUMN trips.updated_at IS 'Time the trip was last updated.';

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

COMMENT ON TABLE itinerary_versions IS
    'Versioned itinerary drafts belonging to a trip.';
COMMENT ON COLUMN itinerary_versions.itinerary_version_id IS 'Stable identifier for this itinerary version.';
COMMENT ON COLUMN itinerary_versions.trip_id IS 'Trip that owns this version.';
COMMENT ON COLUMN itinerary_versions.version_number IS 'Positive, trip-local version sequence number.';
COMMENT ON COLUMN itinerary_versions.name IS 'Optional user-facing name for this itinerary version.';
COMMENT ON COLUMN itinerary_versions.status IS 'Version state: valid, broken, or superseded.';
COMMENT ON COLUMN itinerary_versions.created_at IS 'Time the itinerary version was created.';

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

COMMENT ON TABLE itinerary_version_steps IS
    'Ordered home, activity, and route steps in an itinerary version.';
COMMENT ON COLUMN itinerary_version_steps.itinerary_version_id IS 'Itinerary version containing the step.';
COMMENT ON COLUMN itinerary_version_steps.sequence IS 'One-based position of the step in the itinerary.';
COMMENT ON COLUMN itinerary_version_steps.kind IS 'Step category: home, activity, or route.';
COMMENT ON COLUMN itinerary_version_steps.details IS 'JSON object containing fields specific to the step category.';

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
    UNIQUE (account_id, capture_id),
    UNIQUE (account_id, idea_id)
);

COMMENT ON TABLE ideas IS
    'Durable account-owned capture inbox, including quarantine and enrichment outcomes.';
COMMENT ON COLUMN ideas.idea_id IS 'Stable identifier assigned to this captured idea.';
COMMENT ON COLUMN ideas.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN ideas.capture_id IS 'Client capture identifier, unique within the account.';
COMMENT ON COLUMN ideas.capture IS 'Validated source capture payload stored as JSON.';
COMMENT ON COLUMN ideas.status IS 'Processing state, including quarantine, enrichment, success, and failure states.';
COMMENT ON COLUMN ideas.source_context IS 'Optional user-provided context accompanying the capture.';
COMMENT ON COLUMN ideas.check_result IS 'Structured quarantine check results.';
COMMENT ON COLUMN ideas.enrichment_result IS 'Structured enrichment output, when available.';
COMMENT ON COLUMN ideas.failure_reason IS 'Human-readable reason processing failed, when applicable.';
COMMENT ON COLUMN ideas.created_at IS 'Time the capture was accepted into the inbox.';
COMMENT ON COLUMN ideas.updated_at IS 'Time the idea or its processing state was last updated.';

CREATE INDEX ideas_account_created_idx ON ideas (account_id, created_at DESC, idea_id DESC);
CREATE INDEX ideas_pending_status_idx ON ideas (status, updated_at)
    WHERE status IN ('quarantined', 'pending_enrichment');

CREATE TABLE pipeline_documents (
    document_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    message_id TEXT,
    idea_id UUID,
    itinerary_version_id UUID REFERENCES itinerary_versions(itinerary_version_id) ON DELETE CASCADE,
    source_fingerprint TEXT NOT NULL,
    run_number INTEGER NOT NULL DEFAULT 1,
    stage TEXT NOT NULL,
    stage_results JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (account_id, message_id),
    UNIQUE (account_id, idea_id),
    UNIQUE (account_id, itinerary_version_id),
    CHECK (num_nonnulls(message_id, idea_id, itinerary_version_id) = 1),
    FOREIGN KEY (account_id, message_id)
        REFERENCES agent_chat_messages(account_id, message_id) ON DELETE CASCADE,
    FOREIGN KEY (account_id, idea_id) REFERENCES ideas(account_id, idea_id) ON DELETE CASCADE
);

COMMENT ON TABLE pipeline_documents IS 'Durable working state shared by the Ideas and memory pipelines.';
COMMENT ON COLUMN pipeline_documents.document_id IS 'Identifier carried in PGMQ stage messages.';
COMMENT ON COLUMN pipeline_documents.account_id IS 'Account owning the referenced source.';
COMMENT ON COLUMN pipeline_documents.message_id IS 'Archived message source, when present.';
COMMENT ON COLUMN pipeline_documents.idea_id IS 'Idea capture source, when present.';
COMMENT ON COLUMN pipeline_documents.itinerary_version_id IS 'Saved itinerary snapshot source, when present.';
COMMENT ON COLUMN pipeline_documents.source_fingerprint IS 'Fingerprint of the searchable source input used to schedule this run.';
COMMENT ON COLUMN pipeline_documents.run_number IS 'Generation used to invalidate superseded deliveries.';
COMMENT ON COLUMN pipeline_documents.stage IS 'Next pipeline stage, or its terminal state.';
COMMENT ON COLUMN pipeline_documents.stage_results IS 'Intermediate results keyed by completed stage.';

CREATE TABLE pipeline_dead_letters (
    document_id UUID NOT NULL REFERENCES pipeline_documents(document_id) ON DELETE CASCADE,
    run_number INTEGER NOT NULL,
    stage TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    error_type TEXT NOT NULL,
    failed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, run_number, stage)
);

COMMENT ON TABLE pipeline_dead_letters IS 'Exhausted pipeline stages retained for operator inspection.';
COMMENT ON COLUMN pipeline_dead_letters.document_id IS 'Working document whose stage failed.';
COMMENT ON COLUMN pipeline_dead_letters.run_number IS 'Pipeline run that failed.';
COMMENT ON COLUMN pipeline_dead_letters.stage IS 'Stage that exhausted its delivery budget.';
COMMENT ON COLUMN pipeline_dead_letters.attempts IS 'Number of leases used before recording the failure.';
COMMENT ON COLUMN pipeline_dead_letters.error_type IS 'Safe exception category without source data or credential details.';
COMMENT ON COLUMN pipeline_dead_letters.failed_at IS 'Time the worker recorded the terminal failure.';

-- Account-owned places store only destinations relevant to the account.
CREATE TABLE places (
    account_id UUID NOT NULL REFERENCES users(account_id) ON DELETE CASCADE,
    place_id UUID NOT NULL DEFAULT gen_random_uuid(),
    name TEXT NOT NULL CHECK (btrim(name) <> ''),
    country_code TEXT CHECK (country_code ~ '^[A-Z]{2}$'),
    parent_region TEXT,
    kind TEXT,
    description TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_place_id TEXT,
    point_geometry geometry(Point, 4326),
    boundary_geometry geometry(MultiPolygon, 4326),
    PRIMARY KEY (account_id, place_id),
    UNIQUE (account_id, provider, provider_place_id),
    CHECK (point_geometry IS NULL OR NOT ST_IsEmpty(point_geometry)),
    CHECK (boundary_geometry IS NULL OR
           (NOT ST_IsEmpty(boundary_geometry) AND ST_IsValid(boundary_geometry)))
);

COMMENT ON TABLE places IS
    'Locations bookmarked by an account, with optional coordinates and boundaries.';
COMMENT ON COLUMN places.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN places.place_id IS 'FOGG identifier used by notes and links, independent of the geocoding provider.';
COMMENT ON COLUMN places.name IS 'Canonical or user-facing name of the saved place.';
COMMENT ON COLUMN places.country_code IS 'Optional country as an uppercase ISO 3166-1 alpha-2 code.';
COMMENT ON COLUMN places.parent_region IS 'Optional containing region name, such as a state or prefecture.';
COMMENT ON COLUMN places.kind IS 'Optional normalized place category, such as city, region, or venue.';
COMMENT ON COLUMN places.description IS 'General description of the place. Individual sourced observations belong in place_notes.';
COMMENT ON COLUMN places.provider IS 'Provider or source that resolved this place.';
COMMENT ON COLUMN places.provider_place_id IS 'Optional identifier from the source provider. Unique within the account and provider.';
COMMENT ON COLUMN places.point_geometry IS 'Representative WGS84 point used for proximity searches in metres.';
COMMENT ON COLUMN places.boundary_geometry IS 'Known WGS84 boundary for containment searches. A single polygon is stored as a one-part multipolygon.';

CREATE INDEX places_account_name_idx ON places (account_id, lower(name));
CREATE INDEX places_point_geography_idx ON places USING gist ((point_geometry::geography));
CREATE INDEX places_point_geometry_idx ON places USING gist (point_geometry);
CREATE INDEX places_boundary_geometry_idx ON places USING gist (boundary_geometry);

CREATE TABLE place_aliases (
    account_id UUID NOT NULL,
    place_id UUID NOT NULL,
    alias TEXT NOT NULL CHECK (btrim(alias) <> ''),
    alias_key TEXT NOT NULL CHECK (btrim(alias_key) <> ''),
    PRIMARY KEY (account_id, place_id, alias_key),
    FOREIGN KEY (account_id, place_id) REFERENCES places(account_id, place_id) ON DELETE CASCADE
);

COMMENT ON TABLE place_aliases IS 'Alternate names attached to confirmed account-owned places.';
COMMENT ON COLUMN place_aliases.account_id IS 'Owning account of the referenced place.';
COMMENT ON COLUMN place_aliases.place_id IS 'Saved place to which this alternate name belongs.';
COMMENT ON COLUMN place_aliases.alias IS 'Original alternate name supplied by the place source.';
COMMENT ON COLUMN place_aliases.alias_key IS 'Unicode-normalized and case-folded key for exact name lookup.';

CREATE INDEX place_aliases_account_key_idx ON place_aliases (account_id, alias_key, place_id);

CREATE TABLE place_notes (
    note_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id UUID NOT NULL,
    place_id UUID NOT NULL,
    note TEXT NOT NULL CHECK (btrim(note) <> ''),
    source_ref TEXT,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (account_id, place_id) REFERENCES places(account_id, place_id) ON DELETE CASCADE
);

COMMENT ON TABLE place_notes IS
    'Individual observations about a saved place, such as cuisine or booking information.';
COMMENT ON COLUMN place_notes.note_id IS 'Database-generated place note identifier.';
COMMENT ON COLUMN place_notes.account_id IS 'Owning FOGG account, repeated to enforce account-scoped place linkage.';
COMMENT ON COLUMN place_notes.place_id IS 'Saved place to which this observation belongs.';
COMMENT ON COLUMN place_notes.note IS 'Text of the observation.';
COMMENT ON COLUMN place_notes.source_ref IS 'Optional reference to the source of the observation.';
COMMENT ON COLUMN place_notes.observed_at IS 'When the observation was made, defaulting to when the note was recorded.';
CREATE INDEX place_notes_place_idx ON place_notes (account_id, place_id);

CREATE TABLE message_places (
    account_id UUID NOT NULL,
    message_id TEXT NOT NULL,
    place_id UUID NOT NULL,
    PRIMARY KEY (account_id, message_id, place_id),
    FOREIGN KEY (account_id, message_id)
        REFERENCES agent_chat_messages(account_id, message_id) ON DELETE CASCADE,
    FOREIGN KEY (account_id, place_id) REFERENCES places(account_id, place_id) ON DELETE CASCADE
);

COMMENT ON TABLE message_places IS
    'Links transcript messages to saved places so geographic recall can return the original messages.';
COMMENT ON COLUMN message_places.account_id IS 'Account owning both the message and the place.';
COMMENT ON COLUMN message_places.message_id IS 'Stable identifier of the linked archived message.';
COMMENT ON COLUMN message_places.place_id IS 'Saved place mentioned or otherwise referenced by the message.';
CREATE INDEX message_places_place_idx ON message_places (account_id, place_id, message_id);

CREATE TABLE idea_places (
    account_id UUID NOT NULL,
    idea_id UUID NOT NULL,
    place_id UUID NOT NULL,
    PRIMARY KEY (account_id, idea_id, place_id),
    FOREIGN KEY (account_id, idea_id) REFERENCES ideas(account_id, idea_id) ON DELETE CASCADE,
    FOREIGN KEY (account_id, place_id) REFERENCES places(account_id, place_id) ON DELETE CASCADE
);

COMMENT ON TABLE idea_places IS
    'Links saved ideas to the places they relate to.';
COMMENT ON COLUMN idea_places.account_id IS 'Account owning both the idea and the place.';
COMMENT ON COLUMN idea_places.idea_id IS 'Saved idea linked to the place.';
COMMENT ON COLUMN idea_places.place_id IS 'Related saved place.';
CREATE INDEX idea_places_place_idx ON idea_places (account_id, place_id, idea_id);

CREATE TABLE trip_places (
    account_id UUID NOT NULL,
    trip_id UUID NOT NULL,
    place_id UUID NOT NULL,
    PRIMARY KEY (account_id, trip_id, place_id),
    FOREIGN KEY (account_id, trip_id) REFERENCES trips(account_id, trip_id) ON DELETE CASCADE,
    FOREIGN KEY (account_id, place_id) REFERENCES places(account_id, place_id) ON DELETE CASCADE
);

COMMENT ON TABLE trip_places IS
    'Links saved places to a trip as a whole.';
COMMENT ON COLUMN trip_places.account_id IS 'Account owning both the trip and the place.';
COMMENT ON COLUMN trip_places.trip_id IS 'Trip associated with the place.';
COMMENT ON COLUMN trip_places.place_id IS 'Saved place associated with the trip.';
CREATE INDEX trip_places_place_idx ON trip_places (account_id, place_id, trip_id);

CREATE TABLE itinerary_version_places (
    account_id UUID NOT NULL,
    trip_id UUID NOT NULL,
    itinerary_version_id UUID NOT NULL,
    place_id UUID NOT NULL,
    PRIMARY KEY (account_id, itinerary_version_id, place_id),
    FOREIGN KEY (account_id, trip_id) REFERENCES trips(account_id, trip_id) ON DELETE CASCADE,
    FOREIGN KEY (trip_id, itinerary_version_id)
        REFERENCES itinerary_versions(trip_id, itinerary_version_id) ON DELETE CASCADE,
    FOREIGN KEY (account_id, place_id) REFERENCES places(account_id, place_id) ON DELETE CASCADE
);

COMMENT ON TABLE itinerary_version_places IS
    'Links saved places to a particular itinerary version.';
COMMENT ON COLUMN itinerary_version_places.account_id IS 'Account owning the trip and place.';
COMMENT ON COLUMN itinerary_version_places.trip_id IS 'Trip that owns the itinerary version.';
COMMENT ON COLUMN itinerary_version_places.itinerary_version_id IS 'Itinerary version associated with the place.';
COMMENT ON COLUMN itinerary_version_places.place_id IS 'Saved place included in or referenced by the itinerary version.';
CREATE INDEX itinerary_version_places_place_idx
    ON itinerary_version_places (account_id, place_id, itinerary_version_id);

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

COMMENT ON TABLE retrieval_documents IS
    'Account-scoped canonical text and metadata records from which retrieval indexes are derived.';
COMMENT ON COLUMN retrieval_documents.account_id IS 'Owning FOGG account.';
COMMENT ON COLUMN retrieval_documents.point_id IS 'Stable identifier of the indexed retrieval point within the account.';
COMMENT ON COLUMN retrieval_documents.search_text IS 'Normalized text used by lexical and vector retrieval.';
COMMENT ON COLUMN retrieval_documents.metadata IS 'Structured point metadata stored as a JSON object.';
COMMENT ON COLUMN retrieval_documents.document_length IS 'Token count used by BM25 scoring.';
COMMENT ON COLUMN retrieval_documents.updated_at IS 'Time the indexed document was last replaced or updated.';

CREATE TABLE retrieval_terms (
    account_id UUID NOT NULL,
    point_id TEXT NOT NULL,
    term TEXT NOT NULL CHECK (term <> ''),
    term_frequency INTEGER NOT NULL CHECK (term_frequency > 0),
    PRIMARY KEY (account_id, point_id, term),
    FOREIGN KEY (account_id, point_id)
        REFERENCES retrieval_documents(account_id, point_id) ON DELETE CASCADE
);

COMMENT ON TABLE retrieval_terms IS
    'Per-document token frequencies used to calculate account-scoped BM25 rankings.';
COMMENT ON COLUMN retrieval_terms.account_id IS 'Owning FOGG account, matching the indexed document.';
COMMENT ON COLUMN retrieval_terms.point_id IS 'Indexed retrieval point containing this term.';
COMMENT ON COLUMN retrieval_terms.term IS 'Normalized lexical term.';
COMMENT ON COLUMN retrieval_terms.term_frequency IS 'Number of occurrences of the term in the document.';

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

COMMENT ON TABLE retrieval_vectors IS
    'Embedding vectors for retrieval points, keyed by model and dimensionality.';
COMMENT ON COLUMN retrieval_vectors.account_id IS 'Owning FOGG account, matching the indexed document.';
COMMENT ON COLUMN retrieval_vectors.point_id IS 'Indexed retrieval point represented by the vector.';
COMMENT ON COLUMN retrieval_vectors.model_name IS 'Embedding model identifier used to generate the vector.';
COMMENT ON COLUMN retrieval_vectors.num_dimensions IS 'Expected vector dimension count.';
COMMENT ON COLUMN retrieval_vectors.embedding IS 'pgvector embedding used for semantic similarity search.';

CREATE INDEX retrieval_vectors_account_model_idx
    ON retrieval_vectors (account_id, model_name, num_dimensions, point_id);


CREATE FUNCTION remove_archived_message_index() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM retrieval_documents
    WHERE account_id = OLD.account_id AND point_id = 'message:' || OLD.message_id;
    RETURN OLD;
END;
$$;

CREATE TRIGGER agent_chat_messages_remove_index
AFTER DELETE ON agent_chat_messages
FOR EACH ROW EXECUTE FUNCTION remove_archived_message_index();
