-- Atividade: sessões de um mesmo IP separadas por menos que o intervalo de inatividade.
-- É a unidade classificada; o evento bruto continua só em sensor_event.
CREATE TABLE activity (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    src_ip         INET        NOT NULL,
    first_seen     TIMESTAMPTZ NOT NULL,
    last_seen      TIMESTAMPTZ NOT NULL,
    protocols      TEXT[]      NOT NULL,
    sessions       INTEGER     NOT NULL CHECK (sessions > 0),
    requests       INTEGER     NOT NULL CHECK (requests >= 0),
    max_severity   TEXT        NOT NULL
        CHECK (max_severity IN ('info', 'low', 'medium', 'high', 'critical')),
    signature      CHAR(64)    NOT NULL,
    digest         JSONB       NOT NULL,
    status         TEXT        NOT NULL CHECK (status IN ('pending', 'classified', 'failed')),
    source         TEXT        CHECK (source IN ('rules', 'cache', 'llm')),
    intent         TEXT,
    sophistication TEXT        CHECK (sophistication IN ('low', 'medium', 'high')),
    confidence     TEXT        CHECK (confidence IN ('low', 'medium', 'high')),
    techniques     TEXT[]      NOT NULL DEFAULT '{}',
    summary        TEXT        CHECK (char_length(summary) <= 400),
    model          TEXT,
    attempts       INTEGER     NOT NULL DEFAULT 0,
    last_error     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    classified_at  TIMESTAMPTZ,
    CHECK (last_seen >= first_seen),
    CHECK (status <> 'classified' OR (source IS NOT NULL AND intent IS NOT NULL
                                      AND summary IS NOT NULL AND classified_at IS NOT NULL))
);

CREATE INDEX activity_pending_idx ON activity (first_seen) WHERE status = 'pending';
CREATE INDEX activity_last_seen_idx ON activity (last_seen DESC);

CREATE TABLE activity_session (
    session_id  TEXT   PRIMARY KEY,
    activity_id BIGINT NOT NULL REFERENCES activity (id) ON DELETE CASCADE
);

CREATE INDEX activity_session_activity_idx ON activity_session (activity_id);

-- A chave é o hash do resumo enviado ao modelo: atividades com a mesma sequência de comandos
-- reaproveitam a avaliação sem nova chamada.
CREATE TABLE assessment_cache (
    signature  CHAR(64)    PRIMARY KEY,
    assessment JSONB       NOT NULL,
    model      TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    hits       INTEGER     NOT NULL DEFAULT 0
);

-- O role do classificador é criado pelo initdb do PostGIS. Bancos de teste não o têm.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gridtrap_classifier') THEN
        GRANT SELECT ON sensor_event TO gridtrap_classifier;
        GRANT SELECT, INSERT, UPDATE ON activity, assessment_cache TO gridtrap_classifier;
        GRANT SELECT, INSERT ON activity_session TO gridtrap_classifier;
    END IF;
END
$$;
