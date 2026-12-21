CREATE TABLE messenger_settings (
    channel TEXT PRIMARY KEY CHECK (channel IN ('telegram','max')),
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    all_universities BOOLEAN NOT NULL DEFAULT TRUE,
    version BIGINT NOT NULL DEFAULT 1,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO messenger_settings(channel,enabled) VALUES ('telegram',TRUE), ('max',FALSE);

CREATE TABLE messenger_universities (
    channel TEXT NOT NULL REFERENCES messenger_settings(channel) ON DELETE CASCADE,
    university_id TEXT NOT NULL REFERENCES universities(id) ON DELETE CASCADE,
    PRIMARY KEY (channel,university_id)
);

CREATE VIEW messenger_catalog AS
SELECT m.channel,u.id AS university_id
FROM messenger_settings m CROSS JOIN universities u
WHERE m.enabled AND (m.all_universities OR EXISTS (
    SELECT 1 FROM messenger_universities a WHERE a.channel=m.channel AND a.university_id=u.id
));

CREATE VIEW telegram_delivery_scope AS
SELECT 'schedule'::text AS queue_type,d.id
FROM notification_deliveries d
JOIN schedule_change_events e ON e.id=d.event_id
JOIN groups g ON g.id=e.group_id
JOIN messenger_catalog mc ON mc.university_id=g.university_id AND mc.channel='telegram'
UNION ALL
SELECT 'outbox',o.id
FROM bot_outbox o
JOIN messenger_settings m ON m.channel='telegram' AND m.enabled
LEFT JOIN groups g ON g.id=o.group_id
LEFT JOIN teachers t ON t.id=o.teacher_id
WHERE (o.group_id IS NULL AND o.teacher_id IS NULL)
   OR EXISTS (SELECT 1 FROM messenger_catalog mc WHERE mc.channel=m.channel AND mc.university_id=COALESCE(t.university_id,g.university_id));

CREATE TABLE max_profiles (
    user_id BIGINT PRIMARY KEY,
    state JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE max_inbox (
    id TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    payload TEXT NOT NULL,
    response TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    next_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    attempts INTEGER NOT NULL DEFAULT 0,
    finished_at TIMESTAMPTZ
);
CREATE INDEX max_inbox_pending ON max_inbox(next_at,created_at) WHERE finished_at IS NULL;
CREATE INDEX max_inbox_recipient ON max_inbox(user_id,created_at) WHERE finished_at IS NULL;
