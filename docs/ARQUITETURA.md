# Arquitetura

## Princípio

O sensor é o único componente alcançável pela origem do ataque. Por isso ele é mínimo: sem dependências, sem credenciais e sem chamadas externas. Enriquecimento, persistência e classificação acontecem no backend, fora da superfície exposta.

```mermaid
flowchart LR
    subgraph Exposto [Sensor: um processo, um datastore]
        S1[Modbus :502]
        S2[IEC 104 :2404]
        S3[DNP3 :20000]
    end
    subgraph Backend [Rede interna]
        Q[(Redis Streams)]
        I[Ingestor]
        G[(GeoLite2 .mmdb)]
        DB[(PostgreSQL + PostGIS)]
        PS[(Redis Pub/Sub)]
        API[FastAPI workers]
        C[SessionAggregator + ActivityClassifier]
    end
    W[React + MapLibre GL]

    S1 & S2 & S3 -->|XADD MAXLEN ~| Q
    Q -->|XREADGROUP / XACK| I
    G --> I
    I --> DB
    I -->|PUBLISH| PS
    DB --> C
    C --> DB
    C -->|rede interna llm| LLM[Ollama<br/>modelo local]
    PS --> API
    DB --> API
    API -->|WebSocket| W
```

## Sensor (fases 1 e 5)

```
sensor/src/gridtrap_sensor/
  rtu.py               RtuSensor: um datastore, um listener por protocolo, ciclo de varredura
  listener.py          ProtocolListener e ConnectionGate (semáforo global + limite por IP)
  session.py           SensorSession: leitura com tempo-limite, token bucket, emissão de eventos
  substation.py        SubstationDatastore: pontos, ciclo de varredura, física do alimentador
  modbus/protocol.py   ADU <-> Request, funções puras
  modbus/handler.py    executa a Request no datastore e monta o PDU de resposta
  modbus/session.py    ModbusSessionHandler: ciclo MBAP requisição/resposta
  modbus/classification.py  classificação das funções Modbus
  iec104/apci.py       enquadramento APCI, sequência de 15 bits, janela k/w e t1
  iec104/asdu.py       tipos, causas de transmissão, codificação dos elementos de informação
  iec104/station.py    ControlledStation: mapa de IOAs, comandos, interrogação, classificação
  iec104/session.py    IEC104SessionHandler: máquina de estados STOPPED/STARTED, cíclico, espontâneo
  dnp3/link.py         enlace: cabeçalho 0x05 0x64, CRC-16/DNP, blocos de 16 bytes
  dnp3/transport.py    FIR/FIN, sequência, remontagem limitada e segmentação
  dnp3/application.py  cabeçalhos de objeto, qualificadores, IIN, codificação dos objetos
  dnp3/outstation.py   DNP3Outstation: leitura, escrita, controles com SBO, reinício
  dnp3/session.py      DNP3SessionHandler: funções de enlace, endereço, remontagem e resposta
  events.py            esquema do evento (versionado), protocolo, categoria e severidade
  sinks.py             QueuedSink (fila limitada + lotes), JsonlWriter e FanoutSink
  redis_stream.py      RedisStreamWriter: XADD em pipeline com MAXLEN ~ e backoff
  ratelimit.py         TokenBucketLimiter por IP, com teto LRU de chaves
  config.py            SensorConfig via variáveis de ambiente
  __main__.py          entrada e desligamento por SIGTERM
```

Dependências entre módulos:

```
rtu -> listener -> session -> events, sinks, ratelimit
 |
 +-> modbus/session -> handler -> protocol
 +-> iec104/session -> station -> asdu, apci
 +-> dnp3/session   -> outstation -> application, transport, link
                          |
          (todos) --------+-> substation
```

Cada protocolo implementa só `serve(session, reader, writer)` e devolve o motivo do encerramento. Aceite, limites, tempo-limite de leitura, token bucket e o evento `connection_close` ficam no `ProtocolListener` e na `SensorSession`, iguais para os três.

### Ciclo de uma requisição Modbus

1. `ProtocolListener` pede entrada ao `ConnectionGate`, que recusa a conexão se o semáforo global estiver esgotado ou se o IP já atingiu o limite. O gate é o mesmo para as três portas.
2. `ModbusSessionHandler` lê exatamente 7 bytes (MBAP) com `asyncio.wait_for`.
3. `parse_mbap` exige protocol id 0 e length entre 2 e 254. Se a validação falhar, o sensor captura até 256 bytes adicionais, emite `malformed` e encerra a sessão.
4. Lê `length - 1` bytes de PDU. Como o tamanho já foi validado, a leitura nunca passa de 253 bytes.
5. Consulta o token bucket do IP.
6. `process_pdu` decodifica, executa e devolve o PDU de resposta normal ou de exceção.
7. Responde, classifica e emite o evento.
8. No encerramento, emite `connection_close` com o motivo, o número de requisições, os bytes recebidos e a duração.

### Ciclo IEC 104

1. A conexão começa em STOPPED. Quadros U (STARTDT, STOPDT, TESTFR) recebem a confirmação correspondente; quadro I antes do STARTDT encerra a conexão.
2. O cabeçalho de 2 bytes é lido com tempo-limite de 1 s. Sem dados, o tick confere t1, envia mudança espontânea do disjuntor, medições cíclicas e confirmações pendentes.
3. O comprimento (4 a 253) é validado antes de ler o corpo. N(R) precisa confirmar um quadro enviado e N(S) precisa ser o esperado; qualquer violação encerra a conexão.
4. `ControlledStation.handle` executa a ASDU e devolve as respostas (confirmação, retorno de comando, término) mais a classificação.
5. As respostas entram na fila e saem respeitando a janela k=12. Mais de 64 ASDUs esperando confirmação encerram a conexão.

### Ciclo DNP3

1. Lê os 10 bytes do cabeçalho de enlace. Sem `0x05 0x64` ou com CRC de cabeçalho errado, encerra.
2. Lê o corpo pelo LEN e confere o CRC de cada bloco. Erro de CRC descarta o quadro e continua.
3. Destino diferente do endereço da estação: silêncio e evento `fingerprint`. Broadcast: processa sem responder.
4. Funções de enlace são respondidas ali; dados de usuário vão ao transporte, que remonta até 2048 bytes.
5. `DNP3Outstation.handle` interpreta a aplicação e devolve a resposta, segmentada em quadros de até 249 bytes de transporte. Pedido de reinício encerra a conexão depois da resposta.

## Ingestor (fase 2)

```
ingestor/src/gridtrap_ingestor/
  contract.py          SensorEvent (Pydantic): o evento do stream tratado como entrada hostil
  geoip.py             GeoIPResolver: GeoLite2 City + ASN em MODE_MEMORY, cache LRU
  store.py             EventStore (pool asyncpg), EventRecord, runner de migrações
  migrations/          SQL versionado (0001_sensor_event.sql, 0002_keyset_index.sql)
  consumer.py          StreamConsumer: XREADGROUP, XACK, XAUTOCLAIM, dead letter, PUBLISH ao vivo
  live.py              live_payload: mensagem do canal gridtrap:live
  config.py            IngestorConfig via variáveis de ambiente
  __main__.py          migrações, consumo e desligamento por SIGTERM
```

### Ciclo de um lote

1. Na inicialização: aplica as migrações sob `pg_advisory_xact_lock`, cria o consumer group (`XGROUP CREATE ... MKSTREAM`, tolerando `BUSYGROUP`) e relê a própria PEL com ID `0`.
2. A cada 30 s, roda `XAUTOCLAIM` para assumir entradas paradas há mais de 60 s em outros consumidores.
3. `XREADGROUP ... COUNT 200 BLOCK 5000 STREAMS gridtrap:events >`.
4. Cada entrada passa por `parse_event` (limite de 16 KiB e Pydantic estrito). Se violar o contrato, vai para a dead letter.
5. As entradas válidas são enriquecidas por `GeoIPResolver.resolve`.
6. `executemany` numa transação, com `ON CONFLICT (stream_id) DO NOTHING`. Se o banco recusar o lote por conteúdo, as linhas são reinseridas uma a uma e as recusadas vão para a dead letter.
7. `XACK` de todas as entradas do lote, só depois do commit.
8. `PUBLISH` em `gridtrap:live` dos eventos gravados, em pipeline. Se o Redis falhar aqui, só a notificação ao vivo se perde, porque o evento já está no banco e confirmado.
9. Falhas transitórias de Redis ou Postgres não confirmam nada: o consumidor espera com backoff exponencial e volta a ler a própria PEL.

## API (fase 3)

```
api/src/gridtrap_api/
  app.py               create_app: fábrica com lifespan (pool asyncpg, Redis, LiveFeedHub)
  routes.py            rotas REST e WebSocket, validação de janela de tempo e bbox
  queries.py           SQL parametrizado: eventos (keyset), sessão, mapa, resumo
  schemas.py           modelos de resposta: lista de campos que podem sair da API
  live.py              LiveFeedHub (Pub/Sub -> filas por cliente) e serve_live_client
  pagination.py        EventCursor: (observed_at, id) em base64 URL-safe
  privacy.py           mask_ip: /24 em IPv4, /48 em IPv6
  config.py            ApiConfig via variáveis de ambiente
```

| Rota | Conteúdo |
|---|---|
| `GET /api/v1/events` | eventos paginados por keyset; filtros `since`, `until`, `category`, `severity`, `country_code`, `protocol` |
| `GET /api/v1/sessions/{id}` | linha do tempo de uma sessão, com os detalhes de cada requisição e a avaliação da atividade a que pertence (`activity`, nula se ainda não agrupada) |
| `GET /api/v1/map/sources` | GeoJSON `FeatureCollection` agregado por coordenada; filtro `bbox=oeste,sul,leste,norte` |
| `GET /api/v1/stats/summary` | totais, protocolos, categorias, severidades, atividades por intenção, países e ASNs, num único snapshot `REPEATABLE READ` |
| `WS /api/v1/live` | feed ao vivo, só de saída |
| `GET /health`, `GET /ready` | liveness; prontidão com banco e canal ao vivo |

A documentação OpenAPI interativa fica em `/docs`.

### Fan-out ao vivo

```mermaid
flowchart LR
    I[Ingestor] -->|PUBLISH gridtrap:live| R[(Redis Pub/Sub)]
    R --> H1[worker 1<br/>LiveFeedHub]
    R --> H2[worker 2<br/>LiveFeedHub]
    H1 --> C1[fila por cliente] --> B1[navegadores]
    H2 --> C2[fila por cliente] --> B2[navegadores]
```

1. Cada worker do uvicorn abre uma inscrição no canal ao subir (lifespan) e reconecta com backoff se o Redis cair.
2. Para cada mensagem, o hub valida o JSON, troca `src_ip` por `src_network` e serializa uma vez.
3. A string vai para a fila de cada cliente do worker (256 posições; cheia, descarta a mais antiga).
4. Uma task por cliente envia com tempo-limite de 5 s; outra lê o socket só para detectar o fechamento e recusa qualquer dado recebido.

## Front (fase 4)

```
web/src/
  live/
    feedConnection.ts  LiveFeedConnection: WebSocket com backoff e jitter, stop() idempotente
    attackStore.ts     AttackStore: buffer circular, aviso por evento ao mapa, snapshot limitado à UI
    ringBuffer.ts      buffer circular de capacidade fixa
    liveEvent.ts       parseLiveEvent: validação de cada mensagem recebida
    useLiveFeed.ts     liga a conexão ao ciclo de vida do componente
  map/
    AttackMap.tsx      instância do MapLibre, laço de setData, clique e troca de projeção
    attackGeoJson.ts   monta a FeatureCollection única (histórico, arcos, ao vivo, sensor)
    layers.ts          camadas heatmap, circle e line, filtradas por kind
    basemap.ts         estilo com terra e fronteiras do Natural Earth, sem URLs
    geo.ts             círculo máximo por slerp e desdobramento de longitude
    viewport.ts        zoom inicial de cada projeção
  panels/              resumo, lista ao vivo, detalhe da sessão, barra de status, legenda
  api/                 cliente REST e polling com AbortController
```

```mermaid
flowchart LR
    WS[WebSocket] --> FC[LiveFeedConnection]
    FC -->|parseLiveEvent| ST[AttackStore<br/>ring buffer 500]
    ST -->|aviso por evento| M[AttackMap<br/>setData a cada 200 ms]
    ST -->|snapshot a cada 500 ms| P[Painéis React]
    REST[REST /map/sources] --> M
    REST2[REST /stats/summary] --> P
```

1. Cada mensagem é validada e vai para o buffer circular. Nada disso passa pelo estado do React.
2. O mapa só marca que há mudança. O laço de 200 ms remonta a coleção e chama `setData()` enquanto houver mudança ou evento ao vivo ainda visível.
3. Os painéis leem por `useSyncExternalStore` um snapshot refeito no máximo a cada 500 ms.
4. O histórico e o resumo vêm por polling (60 s e 30 s). Uma falha mantém o último dado exibido.

O nginx serve o bundle e faz proxy de `/api/` e `/api/v1/live` para a API. Página e API ficam na mesma origem, e a CSP não libera nada externo (ADR 0016).

A demonstração pública (`web/demo/`) monta o mesmo `App` com o transporte trocado: as rotas da API e o WebSocket são atendidos no navegador, a partir de sessões gravadas do sensor. É publicada no GitHub Pages e não entra na imagem de produção (ADR 0025).

### Topologia de rede (compose)

| Rede | Tipo | Membros |
|---|---|---|
| `exposed` (10.230.10.0/24) | bridge com portas publicadas (502, 2404, 20000) | sensor (10.230.10.10) |
| `web` | bridge com porta publicada (loopback) | api, web (nginx) |
| `ingest` (10.230.11.0/24) | interna | sensor (10.230.11.10), redis (10.230.11.20), ingestor |
| `live` | interna | redis, api |
| `backend` | interna | ingestor, postgis, api, classifier |
| `llm` | interna | classifier, ollama |
| `llm-pull` | bridge, só no profile `llm` | ollama-pull (download do modelo) |

Sensor e API nunca dividem uma rede. No Redis, cada um tem seu usuário ACL; no Postgres, a API usa o role somente leitura `gridtrap_api` e o classificador o role `gridtrap_classifier`, que só escreve nas tabelas de atividade. O modelo roda no próprio host, na rede interna `llm`: nem ele nem o classificador alcançam a internet. Só o job `ollama-pull`, executado à mão, sai para baixar o modelo. Os endereços dinâmicos saem da metade alta de cada /24, para que os IPs fixos usados no firewall nunca sejam reaproveitados.

## Deploy (fase 5)

```mermaid
flowchart LR
    NET[Internet] -->|502, 2404, 20000| FW[Firewall do provedor]
    ADM[Administrador] -->|22, só o IP dele| FW
    FW --> H[Host Linux<br/>userland-proxy off]
    H -->|DNAT, IP de origem preservado| S[sensor]
    S -->|única saída permitida| R[(redis:6379)]
    S -.->|DROP + LOG| X[internet, host, outros containers]
    ADM -.->|túnel SSH| P[painel e API em 127.0.0.1]
```

- `deploy/docker/daemon.json` desliga o proxy de userland, para que o DNAT entregue o pacote com o IP do cliente.
- `deploy/firewall/sensor-egress.sh` cria a cadeia `GRIDTRAP-SENSOR-EGRESS` e desvia para ela, nas cadeias `DOCKER-USER` e `INPUT`, todo pacote vindo dos dois IPs do sensor. Passam só respostas de conexões estabelecidas e conexões novas para o Redis.
- A unidade `gridtrap-sensor-egress.service` reaplica as regras sempre que o Docker reinicia.
- O job `egress` do CI sobe sensor e Redis num runner Linux e confere o antes e o depois da regra.

Passo a passo em [DEPLOY.md](DEPLOY.md); decisões na ADR 0019.

## Classificador (fase 6)

```
classifier/src/gridtrap_classifier/
  activity.py          SessionAggregator, closed_groups, ActivityDigest: agrupamento e resumo canônico
  rules.py             classify_by_rules, techniques_for, allowed_intents: o que a evidência decide
  prompt.py            PROMPT_VERSION, prompt de sistema, bloco <activity> não confiável
  assessment.py        Assessment, LlmAssessment (Pydantic) e o JSON Schema da saída
  assessor.py          OllamaAssessor: JSON restrito por schema, AssessmentFailed, AssessorUnavailable
  store.py             ActivityStore: lock consultivo, sessões sem atividade, cache, pendentes
  classifier.py        ActivityClassifier.run_cycle, CallBudget
  config.py            ClassifierConfig via variáveis de ambiente
```

```mermaid
flowchart LR
    E[(sensor_event)] --> A[sessões sem atividade<br/>agrupadas por origem]
    A --> D[ActivityDigest<br/>assinatura SHA-256]
    D --> R{regras}
    R -->|casou| S[(activity<br/>source=rules)]
    R -->|ambígua| K{cache}
    K -->|acerto| S2[(activity<br/>source=cache)]
    K -->|falta| P[(activity<br/>pending)]
    P -->|orçamento, por severidade| M[Qwen3.5 4B no Ollama<br/>schema restrito pela evidência]
    M -->|válida| S3[(activity + cache<br/>source=llm)]
    M -->|fora do contrato| F[tentativa++<br/>failed após 3]
```

### Ciclo

1. Escolhe até 100 origens com sessões sem atividade nos últimos 7 dias e algo a fechar (em silêncio há `idle_gap`, com 500 sessões ou com 6 h de duração) e lê até 500 sessões de cada.
2. Agrupa por origem; um grupo fecha no silêncio de `idle_gap`, em 6 h ou em 500 sessões. O último grupo de uma origem com sessões ainda não lidas espera o próximo ciclo.
3. Para cada grupo fechado, lê os eventos (até 5000), monta o resumo e tenta regras e cache. Grava a atividade e as sessões numa transação.
4. Pega até 10 pendentes, mais severas primeiro, enquanto houver orçamento na hora e o ciclo não tiver passado de `cycle_s`. Antes de cada chamada, confere o cache de novo.
5. Monta o schema com as intenções que a evidência permite, chama o modelo e soma as técnicas dos passos. Grava a avaliação e a guarda no cache, ou registra a falha. Ollama fora do ar ou modelo não baixado só adiam.

Decisões nas ADRs 0020 a 0024.

## Roadmap

| Fase | Entrega | Restrições de projeto |
|---|---|---|
| 1 (concluída) | Sensor Modbus/TCP, testes, CI, imagem Docker | asyncio puro, validação de tamanho antes de `struct.unpack`, semáforo, `wait_for` |
| 2 (concluída) | Redis Streams, ingestor, PostGIS, GeoIP | `XADD` com `MAXLEN ~`; consumidor com `XREADGROUP` + `XACK`; GeoIP/ASN offline com `maxminddb`; `GEOGRAPHY(Point, 4326)` com índice GIST e `ST_MakePoint(lon, lat)` |
| 3 (concluída) | API FastAPI (REST + WebSocket) | fan-out entre workers via Redis Pub/Sub; IP mascarado; role somente leitura; paginação keyset |
| 4 (concluída) | Front React + MapLibre GL | um único source GeoJSON com `setData()` e camadas `circle`/`heatmap`/`line`; ring buffer fora do estado React; reconexão com backoff exponencial |
| 5 (concluída) | Deploy em host isolado; sensores IEC 60870-5-104 e DNP3 | host Linux para preservar o IP de origem; egresso do sensor bloqueado na cadeia `DOCKER-USER`, exceto para o Redis; IEC 104: máquina de estados APCI (`0x68`, STARTDT, TESTFR, quadros I/S/U); DNP3: cabeçalho `0x05 0x64` e CRC-16 DNP validado antes de responder |
| 6 (concluída) | Classificação de atividades com regras, cache e modelo local | sessões agrupadas por origem e janela temporal; regras primeiro, modelo local (Ollama) só para atividades ambíguas; cache por assinatura; payload isolado como dado não confiável; técnicas e intenções possíveis derivadas dos passos; saída restrita por schema e validada com Pydantic |
