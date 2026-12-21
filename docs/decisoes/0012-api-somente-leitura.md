# 0012: API com acesso somente leitura e fora da rede do sensor

**Status:** aceita. Amplia a segmentação da ADR 0009.

## Contexto

A API é o segundo componente exposto, depois do sensor. Ela só precisa ler eventos do PostGIS e assinar um canal do Redis. Uma falha nela (injeção, dependência vulnerável, execução remota) não deveria permitir apagar ou falsificar o registro de ataques.

## Decisão

- **Role próprio no Postgres:** `gridtrap_api`, sem superusuário, sem `CREATEDB`/`CREATEROLE` e com limite de 20 conexões. O role recebe `USAGE` no schema e `SELECT` nas tabelas. Como as tabelas só existem depois das migrações do ingestor, a concessão é feita com `ALTER DEFAULT PRIVILEGES FOR ROLE gridtrap`, que vale para tudo o que o dono criar depois.
- **Três camadas no banco:**
  - privilégio: só `SELECT`;
  - padrão do role: `default_transaction_read_only = on`;
  - pool da API: o mesmo ajuste em `server_settings`.

  Além disso, `statement_timeout` de 5 s, tanto no role quanto no pool, para que nenhuma consulta pesada segure uma conexão.
- **Criação do role:** um script em `postgis/initdb/`, executado pelo entrypoint do Postgres na primeira inicialização do volume. A senha vem de `API_DB_PASSWORD` como variável do `psql` (`:'api_password'`), com aspas aplicadas pelo próprio `psql`.
- **Usuário próprio no Redis:** `api` só pode `SUBSCRIBE`, `UNSUBSCRIBE` e `PING`, e só no canal `gridtrap:live`. O `ingestor` ganhou `PUBLISH` nesse canal.
- **Redes:** a API fica em `web` (porta publicada), `live` (interna, só API e Redis) e `backend` (interna, com ingestor e PostGIS). Sensor e API nunca dividem uma rede.
- A porta da API é publicada só em `127.0.0.1`. Na fase 5, a API fica atrás de um proxy reverso com TLS e limite de taxa.
- O uvicorn roda com `--no-server-header`, para não anunciar a versão, e sem access log. O log de acesso registraria o IP de quem visita o mapa, um dado que o projeto não precisa guardar.

## Alternativas consideradas

- **Usar o mesmo usuário do ingestor:** uma falha na API daria escrita e `DROP TABLE`.
- **Criar o role numa migração do ingestor:** a senha teria de estar no SQL versionado ou passar pelo ingestor, que não deveria conhecê-la.
- **Réplica de leitura:** isolaria também a carga, mas é infraestrutura demais para o volume atual. Fica como evolução se as consultas competirem com a ingestão.

## Consequências

- O script de initdb só roda com volume novo. Numa base que já existe, o role precisa ser criado manualmente com o mesmo SQL.
- `.gitattributes` força LF em `*.sh`. Com `core.autocrlf=true` no Windows, um CRLF faria o `sh` do contêiner falhar com `set: Illegal option -`.
- O role lê também `schema_migration`, o que é inofensivo.

## Verificação

| Tentativa como `gridtrap_api` | Resultado |
|---|---|
| `SELECT count(*) FROM sensor_event` | permitido |
| `DELETE FROM sensor_event` | `cannot execute DELETE in a read-only transaction` |
| `BEGIN READ WRITE; DELETE ...` | `permission denied for table sensor_event` |
| `BEGIN READ WRITE; CREATE TABLE ...` | `permission denied for schema public` |
| `SHOW statement_timeout` | `5s` |

| Tentativa como `api` no Redis | Resultado |
|---|---|
| `PUBLISH gridtrap:live` | NOPERM |
| `SUBSCRIBE gridtrap:events` | NOPERM (canal fora do permitido) |
| `XRANGE gridtrap:events` | NOPERM |
| `CONFIG GET` | NOPERM |

| Rede | Resultado |
|---|---|
| API resolvendo `sensor` | nome não resolve |
| Sensor resolvendo `api` | nome não resolve |
