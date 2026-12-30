CREATE TABLE IF NOT EXISTS readings (
    source                text             NOT NULL,
    ts                    timestamptz      NOT NULL,
    "importActiveEnergyT" double precision,
    "currentA"            double precision NOT NULL,
    "currentB"            double precision NOT NULL,
    "currentC"            double precision NOT NULL,
    "voltageA"            double precision NOT NULL,
    "voltageB"            double precision NOT NULL,
    "voltageC"            double precision NOT NULL,
    "activePowerT"        double precision NOT NULL,
    "activePowerA"        double precision NOT NULL,
    "activePowerB"        double precision NOT NULL,
    "activePowerC"        double precision NOT NULL,
    "voltageL12"          double precision,
    "voltageL23"          double precision,
    "voltageL31"          double precision,
    ingested_at           timestamptz      NOT NULL DEFAULT now(),
    PRIMARY KEY (source, ts)
);

CREATE TABLE IF NOT EXISTS quarantine (
    id          bigserial   PRIMARY KEY,
    source      text        NOT NULL,
    ts          timestamptz,
    reason      text        NOT NULL,
    payload     jsonb       NOT NULL,
    ingest_run  bigint,
    reviewed    boolean     NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS quarantine_source_ts ON quarantine (source, ts);

CREATE TABLE IF NOT EXISTS data_flags (
    source      text        NOT NULL,
    ts          timestamptz NOT NULL,
    check_name  text        NOT NULL,
    detail      text,
    ingest_run  bigint,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, ts, check_name)
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id                bigserial   PRIMARY KEY,
    source            text        NOT NULL,
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    status            text        NOT NULL DEFAULT 'running',
    rows_received     integer,
    rows_new          integer,
    rows_clean        integer,
    rows_quarantined  integer,
    gap_hours         integer,
    message           text
);

CREATE TABLE IF NOT EXISTS forecasts (
    source         text             NOT NULL,
    target_ts      timestamptz      NOT NULL,
    role           text             NOT NULL,
    model_version  text             NOT NULL,
    predicted_kw   double precision NOT NULL,
    issued_at      timestamptz      NOT NULL DEFAULT now(),
    PRIMARY KEY (source, target_ts, role)
);

CREATE TABLE IF NOT EXISTS model_events (
    id             bigserial   PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    event          text        NOT NULL,
    model_name     text,
    model_version  text,
    detail         jsonb
);

DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_available_extensions WHERE name = 'timescaledb') THEN
        CREATE EXTENSION IF NOT EXISTS timescaledb;
        PERFORM create_hypertable('readings', 'ts', if_not_exists => TRUE, migrate_data => TRUE);
        PERFORM create_hypertable('forecasts', 'target_ts', if_not_exists => TRUE, migrate_data => TRUE);
    END IF;
END
$$;
