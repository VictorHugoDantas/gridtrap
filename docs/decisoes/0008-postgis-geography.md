# 0008: Modelo de dados no PostGIS

**Status:** aceita

## Contexto

O mapa precisa de consultas espaciais (eventos numa área visível, agregação por raio, distância até a subestação) e de consultas temporais (últimos N eventos, janelas de tempo).

## Decisão

- Uma tabela `sensor_event`, só de inserção, com uma linha por evento.
- A coordenada fica em `GEOGRAPHY(Point, 4326)` com índice GIST. Na inserção, o ponto é montado com `ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)`. A ordem é (x, y) = (longitude, latitude), e um teste garante isso.
- `src_ip` é do tipo `INET`, o que permite consultas por rede (`src_ip << '45.200.0.0/16'`).
- `details` é `JSONB`, porque o conteúdo varia por protocolo e função.
- Índices B-tree em `observed_at DESC`, `src_ip` e `session_id`.
- As migrações são arquivos SQL versionados, aplicados na inicialização do ingestor dentro de uma transação com `pg_advisory_xact_lock`, para que dois ingestores subindo ao mesmo tempo não apliquem a mesma migração.

## Alternativas consideradas

- **`GEOMETRY(Point, 4326)`:** as operações são mais rápidas, mas as distâncias saem em graus. Para medir em metros seria preciso reprojetar ou usar funções esferoidais caso a caso. Como os pontos estão espalhados pelo planeta inteiro, `GEOGRAPHY` dá distâncias corretas em metros direto.
- **Colunas `latitude` e `longitude` numéricas:** simples, mas sem índice espacial nem funções geodésicas.
- **Alembic:** é a ferramenta completa de migração, mas traz o SQLAlchemy só para isso. O runner próprio tem cerca de 20 linhas e usa SQL puro.
- **Particionamento por tempo:** necessário com volume de dezenas de milhões de linhas. Fica para quando houver dados de produção que justifiquem.

## Consequências

- `ST_DWithin(location, ponto, metros)` usa o índice GIST diretamente.
- O teste de integração confere a geodésia: a distância calculada entre São Paulo e Brasília fica entre 860 e 890 km.
- Mudanças de esquema exigem uma nova migração numerada; arquivos antigos nunca são editados.
