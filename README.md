# GridTrap

Honeypot que emula a RTU de um alimentador de distribuição de 13,8 kV, registra cada interação em Modbus/TCP, IEC 60870-5-104 e DNP3, classifica a intenção de cada atividade e alimenta um mapa de ataques em tempo real.

![CI](https://github.com/VictorHugoDantas/gridtrap/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**Status:** as seis fases estão concluídas e validadas com o stack completo rodando localmente. Ver [roadmap](docs/ARQUITETURA.md#roadmap).

**Demonstração:** [victorhugodantas.github.io/gridtrap](https://victorhugodantas.github.io/gridtrap/). É o mesmo painel, com ataques gravados do próprio sensor e origens fictícias. Clique num evento da lista para abrir a sessão e a avaliação. O honeypot em si nunca expõe o painel ([ADR 0025](docs/decisoes/0025-demonstracao-estatica-separada.md)).

[![Painel do GridTrap na demonstração: estatísticas das últimas 24 horas, feed ao vivo, arcos dos ataques no globo e a avaliação de uma atividade que abriu o disjuntor por DNP3](docs/img/painel.png)](https://victorhugodantas.github.io/gridtrap/)

## Contexto

Projeto pessoal de portfólio. Estudo Ciência da Computação no CEUB e faço estágio na área de geoprocessamento da ANEEL; o GridTrap junta os dois assuntos que mais me interessam, segurança e o setor elétrico. Foi construído em seis fases incrementais, cada uma validada com o sistema rodando e com as decisões registradas em [docs/decisoes/](docs/decisoes/).

## Motivação

Protocolos de automação de subestação como Modbus, DNP3 e IEC 60870-5-104 foram projetados para redes isoladas e não têm autenticação. Qualquer cliente que alcance a porta 502 de uma RTU consegue ler medições e comandar a abertura de um disjuntor. Ainda assim, milhares desses equipamentos estão indexados por buscadores como o Shodan.

O GridTrap expõe uma subestação simulada, com comportamento elétrico coerente, para medir quem procura por esses equipamentos, de onde vem e o que tenta executar.

## Fase 1: sensor Modbus/TCP

- Parser e montador de ADU próprios, escritos a partir da especificação. Funções suportadas: 0x01 a 0x06, 0x0F, 0x10, 0x11, 0x16, 0x17 e 0x2B/0x0E (Read Device Identification).
- Datastore com ciclo de varredura em background. As medições evoluem por um processo de Ornstein-Uhlenbeck (ruído correlacionado no tempo e com reversão à média), seguindo uma curva de carga diária e a constante térmica do óleo do transformador.
- Coerência elétrica: abrir o disjuntor 52 zera a corrente e a potência, mas a tensão de barramento permanece.
- Classificação determinística de cada requisição (`fingerprint`, `read`, `write`, `critical_command`, `malformed`, `invalid_function`, `rate_limited`).
- Controle de recursos: semáforo global de conexões, limite por IP, token bucket com teto de memória, `wait_for` em toda leitura e validação do campo length antes de ler o PDU.
- Entrega de eventos fora do event loop, com fila limitada por destino e descarte contabilizado sob flood.
- Núcleo sem dependências; o cliente `redis` é um extra opcional.
- Container sem root, com sistema de arquivos somente leitura e `cap_drop: ALL`.
- Teste de interoperabilidade contra o cliente `pymodbus`.

## Fase 2: pipeline de ingestão

- O sensor publica com `XADD ... MAXLEN ~` em pipeline, com backoff exponencial quando o Redis está fora. O atendimento Modbus nunca espera pelo Redis.
- O ingestor consome com `XREADGROUP` em consumer group e só faz `XACK` depois do commit no banco. A reentrega é idempotente (`UNIQUE` no ID do stream), e as entradas de consumidores mortos são assumidas com `XAUTOCLAIM`.
- O evento é tratado como entrada hostil: contrato Pydantic com `extra="forbid"`, limite de tamanho e validação de cada campo. O que viola o contrato, ou é recusado pelo banco por conteúdo, vai para um stream de dead letter.
- GeoIP e ASN offline, com GeoLite2 carregado em memória e cache LRU. Nenhuma consulta HTTP externa.
- PostGIS com `GEOGRAPHY(Point, 4326)` e índice GIST, montando o ponto com `ST_MakePoint(longitude, latitude)`. As migrações SQL versionadas são aplicadas sob advisory lock.
- Rede segmentada: o sensor não tem rota para o banco. O Redis usa ACL por usuário, e o sensor só pode executar `XADD` em uma única chave.
- Testes de integração contra Redis e PostGIS reais no CI, cobrindo reentrega, recuperação de consumidor morto, dead letter e distância geodésica.

Evento gerado por um comando de abertura do disjuntor:

```json
{
  "event_type": "request",
  "category": "critical_command",
  "severity": "critical",
  "src_ip": "203.0.113.45",
  "details": {
    "function_name": "write_single_coil",
    "address": 0,
    "values": [0],
    "breaker_command": "open",
    "raw_hex": "000500000006010500000000"
  }
}
```

## Fase 3: API e feed ao vivo

- FastAPI com fábrica e lifespan, pool asyncpg e SQL escrito à mão e parametrizado. Documentação OpenAPI em `/docs`.
- Feed ao vivo por WebSocket com fan-out entre workers via Redis Pub/Sub. Cada worker tem uma inscrição no canal e repassa só aos seus clientes. Validado com 2 workers e 20 clientes distribuídos entre eles.
- Backpressure por cliente: fila limitada que descarta o evento mais antigo, tempo-limite de envio e limite de conexões. O feed é só de saída, e o `Origin` é verificado no handshake.
- IP mascarado na borda pública (`/24` em IPv4, `/48` em IPv6). Os modelos de resposta funcionam como lista de campos permitidos.
- Paginação keyset por `(observed_at, id)` com cursor opaco validado. O mapa sai em GeoJSON agregado por coordenada, com filtro por bounding box no índice GIST.
- Banco somente leitura em três camadas: privilégio só de `SELECT`, transação read-only por padrão no role e no pool, e `statement_timeout`. O Redis tem um usuário que só assina um canal.
- Testes de integração contra PostGIS, Redis e servidores uvicorn reais. O caminho de escrita e o payload ao vivo vêm do próprio ingestor, o que testa o contrato entre os pacotes.

Mensagem do feed ao vivo (campos principais):

```json
{
  "schema_version": 1,
  "id": "1796760054373-3",
  "observed_at": "2026-12-08T20:00:54.369Z",
  "category": "critical_command",
  "severity": "critical",
  "src_network": "203.0.113.0/24",
  "country_code": "BR",
  "asn": 64500,
  "longitude": -46.6361,
  "latitude": -23.5475,
  "function_name": "write_single_coil"
}
```

## Fase 4: mapa de ataques

- React 19 com TypeScript estrito e MapLibre GL em WebGL. Globo como projeção padrão, com alternância para Mercator.
- Um único source GeoJSON atualizado por `setData()` alimenta camadas nativas de `heatmap`, `circle` e `line`. Nenhum ataque vira elemento DOM.
- Arcos em círculo máximo de cada origem até o sensor, que tratam a travessia do antimeridiano. Eventos ao vivo esmaecem e saem do mapa depois de 30 s.
- Os eventos do WebSocket ficam fora do estado React, num buffer circular de tamanho fixo. O mapa redesenha a cada 200 ms, e os painéis recebem um snapshot a cada 500 ms via `useSyncExternalStore`.
- Reconexão com backoff exponencial e jitter. Os códigos de fechamento em que a API pede espera (1013 e 1008) têm intervalo mínimo de 15 s. O cleanup do `useEffect` fecha o socket e cancela a reconexão.
- Mapa-base do Natural Earth embutido no bundle: nenhum tile, fonte ou script de terceiros. A CSP não libera nenhuma origem externa nem `'unsafe-inline'`.
- Dado de atacante é sempre renderizado como texto. O ESLint proíbe as APIs que interpretam HTML, e testes conferem que payloads com `<script>` e `<img onerror>` aparecem literais.
- nginx sem root serve o bundle e faz proxy de `/api` e do WebSocket na mesma origem.

## Fase 5: IEC 104, DNP3 e deploy

- Uma RTU, três protocolos: Modbus na 502, IEC 104 na 2404 e DNP3 na 20000 leem e escrevem o mesmo datastore. Um disjuntor aberto por DNP3 aparece aberto no Modbus e é reportado espontaneamente a quem está conectado em IEC 104. Semáforo, limite por IP e token bucket são compartilhados entre os três.
- IEC 104 com máquina de estados APCI: quadros I, S e U, STARTDT/STOPDT/TESTFR, números de sequência de 15 bits e janela k=12, w=8 com t1 de 15 s. Quadro I antes do STARTDT, N(S) fora de sequência ou N(R) inválido encerram a conexão, como numa estação real.
- Interrogação geral, medições cíclicas e mudança espontânea do disjuntor com tempo CP56. Comandos simples, duplos, setpoints e comandos de sistema, com as respostas negativas da norma (COT 44 a 47).
- DNP3 com as três camadas: CRC-16/DNP no cabeçalho e em cada bloco de 16 bytes, transporte com remontagem limitada e aplicação com qualificadores, IIN e atributos do dispositivo. Quadro com CRC errado é descartado sem resposta; quadro para outro endereço não recebe resposta e vira evento de `fingerprint`.
- Select-before-operate validado (mesmos objetos, sequência seguinte e no máximo 10 s). Pedido de reinício responde com o tempo de espera e derruba a conexão.
- Interoperabilidade do IEC 104 provada com a lib60870 (pacote `c104`) nos testes, inclusive abrindo o disjuntor.
- Deploy em host Linux com `userland-proxy` desligado para preservar o IP de origem. O sensor tem IP fixo e todo tráfego novo que parte dele é descartado na cadeia `DOCKER-USER`, exceto para o Redis. Um job do CI prova o bloqueio num runner Linux. Roteiro em [docs/DEPLOY.md](docs/DEPLOY.md).
- API com filtro `protocol` e contagem por protocolo no resumo; o painel mostra o protocolo de cada evento.

## Fase 6: classificação de atividades

- Sessões da mesma origem viram uma **atividade** quando a origem fica 15 minutos em silêncio (no máximo 6 h por atividade). Uma varredura de mil conexões é avaliada uma vez, não mil.
- Cada atividade vira um resumo canônico de vocabulário fechado: protocolos, passos (categoria, função, alvo no mapa de registradores, faixa de repetição), motivos de encerramento e prefixos hexadecimais. Strings do atacante que não casam com `^[A-Za-z0-9_]{1,48}$` viram `unrecognized`.
- Regras resolvem o óbvio sem custo: varredura de portas, tráfego não industrial, identificação do equipamento e leitura pura. Escrita, comando crítico e função inválida vão para o modelo.
- O SHA-256 do resumo e da versão do prompt é a chave do cache: o mesmo roteiro vindo de outra origem reaproveita a avaliação.
- O modelo é local e gratuito: Qwen3.5 4B servido pelo Ollama, escolhido num benchmark de cinco modelos pequenos (ADR 0024). Ele recebe o resumo num bloco marcado como dado não confiável e responde em JSON restrito por schema, validado de novo com Pydantic: intenção, sofisticação, confiança e um resumo em português.
- A evidência manda no que é objetivo. Severidade e técnicas do MITRE ATT&CK for ICS saem dos passos, não do modelo, e um comando no disjuntor ou um pedido de reinício restringe a intenção a `disruption` no próprio schema da resposta.
- Resposta fora do contrato conta como tentativa; servidor fora do ar ou modelo não baixado só adiam. Nenhuma chamada nova começa depois de um ciclo de duração, para o modelo lento não atrasar as regras.
- Serviço próprio com role de banco que não apaga nem altera eventos e lock consultivo para rodar uma instância por vez. Classificador e Ollama ficam numa rede interna, sem saída para a internet; o modelo é baixado uma vez por um job separado.
- A linha do tempo da sessão traz a avaliação da atividade, e o resumo das 24 h conta atividades por intenção.

## Execução local

```bash
cd sensor
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m gridtrap_sensor                 # Modbus 5020, IEC 104 2404, DNP3 20000
python scripts/simulate_attack.py --protocol all
pytest
```

Pipeline completo com Docker:

```bash
cp .env.example .env              # preencha as senhas
docker compose up --build
python sensor/scripts/simulate_attack.py --protocol modbus --port 502
python sensor/scripts/simulate_attack.py --protocol iec104
python sensor/scripts/simulate_attack.py --protocol dnp3
docker compose exec postgis psql -U gridtrap -c \
  "SELECT observed_at, protocol, src_ip, category, severity FROM sensor_event ORDER BY observed_at DESC LIMIT 10"
docker compose exec postgis psql -U gridtrap -c \
  "SELECT last_seen, status, source, intent, sessions, max_severity FROM activity ORDER BY id DESC LIMIT 10"
```

As atividades aparecem depois de 15 minutos de silêncio da origem (`GRIDTRAP_ACTIVITY_IDLE_GAP_S` encurta isso para testes). Antes do primeiro `up`, baixe o modelo local (cerca de 3,3 GB) com `docker compose --profile llm run --rm ollama-pull`; sem ele, as atividades ambíguas ficam pendentes. Com GPU NVIDIA, some `-f docker-compose.gpu.yml` aos comandos do compose.

Painel em `http://localhost:8080` (porta definida por `GRIDTRAP_WEB_PORT`). API em `http://localhost:8000/docs` (porta definida por `GRIDTRAP_API_PORT`) e feed ao vivo em `ws://localhost:8000/api/v1/live`.

Front em modo de desenvolvimento, com a API do compose no ar:

```bash
cd web
npm ci
npm run dev                       # http://localhost:5173, /api repassado para GRIDTRAP_API_URL
npm test
```

A demonstração pública é um site estático, gerado em `web/dist-demo` por `npm run build:demo` e publicado pelo workflow [pages.yml](.github/workflows/pages.yml).

A posição do sensor no mapa vem de `GRIDTRAP_SENSOR_LONLAT` (`longitude,latitude`), aplicada no build da imagem.

Para geolocalizar, crie uma conta gratuita no GeoLite2, preencha `GEOIPUPDATE_*` no `.env` e rode `docker compose --profile geoip run --rm geoipupdate`.

Testes de integração locais: `GRIDTRAP_TEST_REDIS_URL` e `GRIDTRAP_TEST_DATABASE_URL` apontando para instâncias descartáveis. Os testes da API e do classificador importam o ingestor: `pip install -e ../ingestor -e ".[dev]"` dentro de `api/` ou `classifier/`. Nenhum teste carrega modelo.

## Arquitetura

```mermaid
flowchart LR
    A[Origem externa] -->|Modbus/TCP :502| S[Sensor asyncio<br/>datastore único]
    A -->|IEC 104 :2404| S
    A -->|DNP3 :20000| S
    S -->|XADD| Q[(Redis Streams)]
    Q -->|XREADGROUP / XACK| I[Ingestor<br/>GeoLite2 offline]
    I --> DB[(PostGIS)]
    DB <--> C[Classificador<br/>regras, cache, modelo local]
    C --> LLM[Ollama<br/>Qwen3.5 4B]
    I -->|PUBLISH| PS[(Redis Pub/Sub)]
    PS --> API[FastAPI<br/>REST + WebSocket]
    DB --> API
    API --> W[React + MapLibre GL]
```

Detalhes em [docs/ARQUITETURA.md](docs/ARQUITETURA.md). As decisões de projeto e seus trade-offs estão em [docs/decisoes/](docs/decisoes/).

## Uso responsável

O sensor apenas recebe conexões e nunca inicia tráfego; em produção, o firewall descarta qualquer conexão que parta dele, exceto para o Redis. Deve rodar em um host isolado, sem rota para nenhum sistema real. O `simulate_attack.py` serve apenas para validar uma instância própria.

## Licença

MIT
