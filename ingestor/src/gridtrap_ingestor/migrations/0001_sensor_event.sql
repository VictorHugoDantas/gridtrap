CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE sensor_event (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- ID da entrada no Redis Stream: torna a reentrega (at-least-once) idempotente.
    stream_id          TEXT        NOT NULL UNIQUE,
    observed_at        TIMESTAMPTZ NOT NULL,
    ingested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    sensor_id          TEXT        NOT NULL,
    protocol           TEXT        NOT NULL,
    session_id         TEXT        NOT NULL,
    event_type         TEXT        NOT NULL,
    category           TEXT        NOT NULL,
    severity           TEXT        NOT NULL
        CHECK (severity IN ('info', 'low', 'medium', 'high', 'critical')),
    src_ip             INET        NOT NULL,
    src_port           INTEGER     NOT NULL CHECK (src_port BETWEEN 0 AND 65535),
    country_code       CHAR(2),
    city               TEXT,
    asn                BIGINT,
    as_org             TEXT,
    accuracy_radius_km INTEGER,
    -- GEOGRAPHY calcula distâncias e áreas sobre o elipsoide WGS 84, em metros.
    location           GEOGRAPHY(Point, 4326),
    details            JSONB       NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX sensor_event_location_gix ON sensor_event USING GIST (location);
CREATE INDEX sensor_event_observed_at_idx ON sensor_event (observed_at DESC);
CREATE INDEX sensor_event_src_ip_idx ON sensor_event (src_ip);
CREATE INDEX sensor_event_session_idx ON sensor_event (session_id);
