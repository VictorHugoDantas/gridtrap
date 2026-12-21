# 0023: Classificador como serviço próprio, com role e saída de rede dedicados

**Status:** aceita. Revista pela ADR 0024: a rede `llm` passou a ser interna, com o modelo no próprio host.

## Contexto

O classificador precisa ler eventos, escrever avaliações e falar com a API da Anthropic na internet. Nenhum dos serviços existentes deveria ganhar essas permissões: o ingestor fica na rede do sensor, e a API é somente leitura e atende o navegador.

## Decisão

- **Serviço separado** (`classifier/`), um laço asyncio que roda um ciclo por minuto. A migração das tabelas `activity`, `activity_session` e `assessment_cache` fica no ingestor, que continua sendo o dono do esquema.
- **Role `gridtrap_classifier`**, criado no init do PostGIS: `SELECT` em `sensor_event`, `SELECT`/`INSERT`/`UPDATE` em `activity` e `assessment_cache`, `SELECT`/`INSERT` em `activity_session`. Não apaga nada e não altera eventos. Limite de 4 conexões e `statement_timeout` de 15 s. A API lê as novas tabelas pelos privilégios padrão do role somente leitura (ADR 0012), sem o IP de origem.
- **Rede `llm`**, uma bridge comum com saída para a internet, da qual só o classificador participa. Ele fica em `backend` (PostGIS) e `llm`; não alcança o Redis, o sensor nem a API.
- **Uma instância por vez**, garantida por `pg_try_advisory_lock` numa conexão dedicada. Uma segunda instância encerra na partida em vez de duplicar chamadas pagas.
- **Sem chave, sem modelo.** Com `ANTHROPIC_API_KEY` vazia, o classificador roda só regras e cache, e as atividades ambíguas ficam pendentes até haver chave.

## Alternativas consideradas

- **Classificar dentro do ingestor:** menos um container, mas o ingestor passaria a ter saída para a internet estando na mesma rede que o sensor, e uma lentidão da API externa atrasaria a ingestão.
- **Classificar na API sob demanda:** a avaliação só existiria quando alguém abrisse a sessão, a API precisaria de escrita no banco e o custo seguiria o tráfego do painel.
- **Fila de jobs (Celery, RQ):** resolve concorrência, mas um laço único com lock consultivo é suficiente para um volume de dezenas de chamadas por hora.

## Consequências

- A senha `CLASSIFIER_DB_PASSWORD` só é aplicada na primeira criação do volume, como a da API. Um banco já existente precisa recriar o volume ou criar o role à mão.
- A saída para a internet não é restrita a `api.anthropic.com` no compose; em produção, o firewall do host pode limitar a rede `llm` ao destino da API.
- Se o classificador cair, nada mais para: os eventos continuam entrando e as atividades são agrupadas quando ele voltar, dentro do `lookback` de 7 dias.
