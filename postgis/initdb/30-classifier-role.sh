#!/bin/sh
# Role do classificador de atividades. Os GRANTs ficam na migração 0003, que cria as tabelas:
# leitura de sensor_event e escrita só nas tabelas de atividade.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -v classifier_password="$CLASSIFIER_DB_PASSWORD" <<'SQL'
CREATE ROLE gridtrap_classifier LOGIN PASSWORD :'classifier_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 4;
ALTER ROLE gridtrap_classifier SET statement_timeout = '15s';
GRANT USAGE ON SCHEMA public TO gridtrap_classifier;
SQL
