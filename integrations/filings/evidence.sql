-- Record only releases actually observed on the local service. Never infer
-- historical availability from the date printed on a later archive.
CREATE TABLE IF NOT EXISTS filing_seen (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job text NOT NULL,
    release_id text NOT NULL REFERENCES release,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS seen_job ON filing_seen(job,recorded_at DESC,seq DESC);
CREATE TABLE IF NOT EXISTS filing_header (
    release_id text NOT NULL, accession text NOT NULL,
    amendment boolean, period_start date, period_end date, original_filed date,
    exclusion text, PRIMARY KEY(release_id,accession),
    FOREIGN KEY(release_id,accession) REFERENCES filing
);
CREATE INDEX IF NOT EXISTS revision_end ON filing_header(release_id,period_end);
CREATE TABLE IF NOT EXISTS accounting_batch (
    batch text PRIMARY KEY, release_id text NOT NULL REFERENCES release, parser text NOT NULL,
    indexed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    receipts int NOT NULL, passages int NOT NULL
);
CREATE INDEX IF NOT EXISTS accounting_version ON accounting_batch(release_id,indexed_at DESC);
CREATE TABLE IF NOT EXISTS accounting_section (
    batch text NOT NULL REFERENCES accounting_batch,
    accession text NOT NULL, ordinal int NOT NULL, kind text NOT NULL,
    scope text NOT NULL, topic text NOT NULL, topic_key text NOT NULL, title text NOT NULL,
    digest text NOT NULL, preview text NOT NULL,
    PRIMARY KEY(batch,accession,ordinal)
);
CREATE INDEX IF NOT EXISTS accounting_match ON accounting_section(batch,kind,accession);
