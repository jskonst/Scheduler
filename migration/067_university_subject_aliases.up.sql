CREATE TABLE ai_subject_aliases (
    university_id TEXT NOT NULL REFERENCES universities(id) ON DELETE CASCADE,
    alias TEXT NOT NULL CHECK (length(trim(alias)) BETWEEN 1 AND 100),
    value TEXT NOT NULL CHECK (length(trim(value)) BETWEEN 1 AND 512),
    PRIMARY KEY (university_id, alias)
);
