CREATE TABLE scheduler_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    max_id BIGINT UNIQUE CHECK (max_id > 0),
    recovery_hash TEXT UNIQUE,
    training_consent BOOLEAN NOT NULL DEFAULT FALSE,
    revision BIGINT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO scheduler_accounts(owner_id) SELECT id FROM users ON CONFLICT DO NOTHING;

CREATE FUNCTION scheduler_account_created() RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
    INSERT INTO scheduler_accounts(owner_id) VALUES(NEW.id) ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION scheduler_account_created() FROM PUBLIC;
CREATE TRIGGER scheduler_account_created AFTER INSERT ON users FOR EACH ROW EXECUTE FUNCTION scheduler_account_created();

CREATE TABLE ai_dialogs (
    account_id UUID PRIMARY KEY REFERENCES scheduler_accounts ON DELETE CASCADE,
    memory JSONB NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE ai_pending (
    account_id UUID REFERENCES scheduler_accounts ON DELETE CASCADE,
    surface TEXT NOT NULL,
    ticket UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    proposal JSONB NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY(account_id,surface)
);
CREATE TABLE ai_receipts (
    account_id UUID REFERENCES scheduler_accounts ON DELETE CASCADE,
    surface TEXT NOT NULL,
    request_id TEXT NOT NULL,
    result JSONB NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY(account_id,surface,request_id)
);
CREATE INDEX ai_receipts_expiry ON ai_receipts(expires_at);

CREATE TABLE scheduler_access (
    token_hash TEXT PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES scheduler_accounts ON DELETE CASCADE,
    channel TEXT NOT NULL,
    purpose TEXT NOT NULL,
    peer UUID REFERENCES scheduler_accounts ON DELETE CASCADE,
    state JSONB NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL DEFAULT NOW()+interval '10 minutes'
);
CREATE INDEX scheduler_access_owner ON scheduler_access(account_id,expires_at);
CREATE TABLE max_delivery_settings (
    max_id BIGINT PRIMARY KEY REFERENCES scheduler_accounts(max_id) ON DELETE CASCADE ON UPDATE CASCADE,
    daily_time TIME,
    reminder_minutes INTEGER CHECK(reminder_minutes BETWEEN 5 AND 180),
    since_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE max_deliveries (
    max_id BIGINT REFERENCES max_delivery_settings ON DELETE CASCADE,
    job TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL,
    next_at TIMESTAMPTZ,
    PRIMARY KEY(max_id,job)
);
CREATE TABLE ai_permissions (
    user_id TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    examples BOOLEAN NOT NULL DEFAULT FALSE,
    dictionary BOOLEAN NOT NULL DEFAULT FALSE,
    stats BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE ai_dictionary (
    alias TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('university','subject'))
);
CREATE TABLE ai_examples (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    phrase TEXT NOT NULL,
    reason TEXT NOT NULL,
    labels JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE ai_contributions (
    example_id UUID PRIMARY KEY REFERENCES ai_examples ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES scheduler_accounts ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    UNIQUE(account_id,fingerprint)
);
CREATE TABLE ai_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    invalidated BOOLEAN NOT NULL DEFAULT FALSE,
    metrics JSONB NOT NULL DEFAULT '{}',
    version TEXT,
    active BOOLEAN NOT NULL DEFAULT FALSE,
    published_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX ai_active_version ON ai_runs(active) WHERE active;
CREATE UNIQUE INDEX ai_training ON ai_runs((1)) WHERE status IN ('queued','running');
CREATE TABLE ai_run_examples (
    run_id UUID REFERENCES ai_runs ON DELETE CASCADE,
    example_id UUID REFERENCES ai_examples ON DELETE CASCADE,
    PRIMARY KEY(run_id,example_id)
);
CREATE FUNCTION scheduler_ai_forget() RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
    IF TG_TABLE_NAME='scheduler_accounts' THEN
        DELETE FROM ai_examples WHERE id IN (SELECT example_id FROM ai_contributions WHERE account_id=OLD.id);
    ELSE
        UPDATE ai_runs SET invalidated=TRUE WHERE id IN (SELECT run_id FROM ai_run_examples WHERE example_id=OLD.id);
    END IF;
    RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION scheduler_ai_forget() FROM PUBLIC;
CREATE TRIGGER ai_forget_owner BEFORE DELETE ON scheduler_accounts FOR EACH ROW EXECUTE FUNCTION scheduler_ai_forget();
CREATE TRIGGER ai_withdraw AFTER UPDATE OF training_consent ON scheduler_accounts FOR EACH ROW WHEN(OLD.training_consent AND NOT NEW.training_consent) EXECUTE FUNCTION scheduler_ai_forget();
CREATE TRIGGER ai_invalidate BEFORE DELETE ON ai_examples FOR EACH ROW EXECUTE FUNCTION scheduler_ai_forget();
CREATE TABLE ai_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    object_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE ai_settings (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK(singleton),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    threshold INTEGER NOT NULL DEFAULT 100 CHECK(threshold>0),
    interval_days INTEGER NOT NULL DEFAULT 7 CHECK(interval_days>0)
);
INSERT INTO ai_settings DEFAULT VALUES;
DO $$
BEGIN
    EXECUTE format('ALTER FUNCTION scheduler_account_created() SET search_path TO pg_catalog, %I, pg_temp',current_schema());
    EXECUTE format('ALTER FUNCTION scheduler_ai_forget() SET search_path TO pg_catalog, %I, pg_temp',current_schema());
END $$;
