#!/bin/sh
# Executado pelo entrypoint do Postgres apenas na primeira inicialização do volume.
# As tabelas ainda não existem aqui (o ingestor aplica as migrações depois), por isso o
# SELECT é concedido via ALTER DEFAULT PRIVILEGES sobre o que o dono criar no futuro.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -v api_password="$API_DB_PASSWORD" \
    -v owner="$POSTGRES_USER" <<'SQL'
CREATE ROLE gridtrap_api LOGIN PASSWORD :'api_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 20;
ALTER ROLE gridtrap_api SET default_transaction_read_only = on;
ALTER ROLE gridtrap_api SET statement_timeout = '5s';
GRANT USAGE ON SCHEMA public TO gridtrap_api;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public GRANT SELECT ON TABLES TO gridtrap_api;
SQL
