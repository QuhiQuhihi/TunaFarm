CREATE TABLE IF NOT EXISTS market_active (
    job text PRIMARY KEY,
    release_id text UNIQUE NOT NULL REFERENCES release(id),
    fingerprint text NOT NULL,
    provenance jsonb NOT NULL,
    counts jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS market_history (
    release_id text PRIMARY KEY REFERENCES release(id),
    job text NOT NULL,
    provenance jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS filing_summary (
    release_id text NOT NULL,
    accession text NOT NULL,
    insight jsonb NOT NULL,
    PRIMARY KEY (release_id, accession),
    FOREIGN KEY (release_id,accession) REFERENCES filing
);
CREATE TABLE IF NOT EXISTS filing_review (
    release_id text NOT NULL,
    accession text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT current_timestamp,
    insight jsonb NOT NULL,
    evidence jsonb NOT NULL,
    PRIMARY KEY (release_id, accession, created_at),
    FOREIGN KEY (release_id,accession) REFERENCES filing
);
CREATE INDEX IF NOT EXISTS filing_symbol ON filing(symbol, filed DESC);
CREATE INDEX IF NOT EXISTS filing_receipt ON filing(accession, release_id);
