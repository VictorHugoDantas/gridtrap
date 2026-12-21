# 0006: Redis Streams com entrega at-least-once e idempotência no banco

**Status:** aceita

## Contexto

Os sensores produzem eventos em rajadas: uma varredura gera centenas de conexões em segundos. O banco pode ficar indisponível por alguns minutos (manutenção, reinício), e nenhum evento de ataque pode se perder nessas janelas. Também é preciso poder rodar mais de um ingestor.

## Decisão

- **Transporte:** Redis Streams. O sensor faz `XADD` com `MAXLEN ~ 1.000.000`, e os ingestores formam um consumer group (`XREADGROUP`).
- **Confirmação:** o `XACK` só acontece depois do `COMMIT` no PostGIS. Se o processo morrer entre os dois, a entrada continua na Pending Entries List (PEL) e é reentregue.
- **Idempotência:** o ID da entrada no stream é gravado em `sensor_event.stream_id` com `UNIQUE` e `ON CONFLICT DO NOTHING`. A reentrega nunca duplica linhas.
- **Recuperação:** ao iniciar, o consumidor relê a própria PEL (`XREADGROUP` com ID `0`). A cada 30 s, assume as entradas paradas há mais de 60 s em consumidores mortos (`XAUTOCLAIM`).
- **Mensagens envenenadas:** uma entrada que viola o contrato, ou que o banco recusa por conteúdo (`DataError`, por exemplo `\u0000` em JSONB), vai para `gridtrap:events:dead` com o motivo e é confirmada. Quando um lote falha por conteúdo, as linhas são reprocessadas uma a uma para isolar apenas a culpada.

## Alternativas consideradas

- **Redis Pub/Sub:** é fire-and-forget, sem persistência nem confirmação. Consumidor desconectado perde a mensagem. Fica reservado ao fan-out em tempo real (fase 3), onde perder um evento na tela é aceitável.
- **Kafka:** oferece as mesmas garantias com retenção maior, mas o custo operacional (KRaft, partições, JVM) não se justifica no volume de um honeypot.
- **RabbitMQ:** também atende, mas o Redis já é necessário para o fan-out da fase 3. Um componente a menos.
- **Gravar direto do sensor no Postgres:** colocaria uma credencial de banco na máquina exposta e acoplaria a disponibilidade do sensor à do banco.

## Consequências

- A semântica de entrega é at-least-once com efeito exactly-once no banco, graças à idempotência.
- O `MAXLEN ~` limita a memória do Redis. Se os ingestores ficarem parados por tempo suficiente para o stream dar a volta, os eventos mais antigos são perdidos, e isso é visível pelo lag do grupo.
- O `stream_id` só é único dentro de um stream. Se no futuro houver um stream por protocolo, a chave de idempotência passa a ser `(stream, stream_id)`.
