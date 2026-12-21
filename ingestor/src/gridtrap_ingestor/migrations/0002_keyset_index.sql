-- Paginação keyset da API ordena por (observed_at, id); o índice cobre a ordem e o desempate.
CREATE INDEX sensor_event_observed_at_id_idx ON sensor_event (observed_at DESC, id DESC);
DROP INDEX sensor_event_observed_at_idx;

CREATE INDEX sensor_event_category_observed_at_idx ON sensor_event (category, observed_at DESC);
