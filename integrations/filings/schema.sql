CREATE TABLE IF NOT EXISTS release (
    id text PRIMARY KEY,
    starts date NOT NULL,
    ends date NOT NULL,
    price_rows bigint NOT NULL,
    feed_version timestamptz NOT NULL,
    assembled_at timestamptz NOT NULL DEFAULT current_timestamp,
    CHECK (starts <= ends)
);
CREATE TABLE IF NOT EXISTS active (
    singleton boolean PRIMARY KEY CHECK (singleton),
    id text NOT NULL REFERENCES release
);
CREATE TABLE IF NOT EXISTS filing (
    release_id text NOT NULL REFERENCES release,
    accession text NOT NULL,
    regulator text NOT NULL,
    issuer_id text NOT NULL,
    symbol text NOT NULL,
    issuer_name text NOT NULL,
    filed date NOT NULL,
    form text,
    narrative jsonb,
    sections int NOT NULL,
    PRIMARY KEY (release_id,accession),
    CHECK ((narrative IS NULL) = (sections = 0))
);
CREATE TABLE IF NOT EXISTS fact (
    release_id text NOT NULL,
    accession text NOT NULL,
    ordinal int NOT NULL,
    metric text NOT NULL,
    concept text NOT NULL,
    amount numeric NOT NULL,
    unit text NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL,
    period_kind text NOT NULL,
    current_period boolean NOT NULL,
    source text NOT NULL,
    source_version text NOT NULL,
    source_url text NOT NULL,
    accepted_at timestamptz,
    available_at timestamptz,
    acquired_at timestamptz NOT NULL,
    original_fields jsonb NOT NULL,
    PRIMARY KEY (release_id,accession,ordinal),
    FOREIGN KEY (release_id,accession) REFERENCES filing,
    CHECK (period_start <= period_end)
);
CREATE INDEX IF NOT EXISTS fact_lookup ON fact(release_id,metric,unit,period_kind,amount) WHERE current_period;
CREATE INDEX IF NOT EXISTS filing_lookup ON filing(release_id,issuer_id,filed);
