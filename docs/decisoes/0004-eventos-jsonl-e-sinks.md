# 0004: Eventos em JSON Lines com escrita fora do event loop

**Status:** aceita

## Contexto

Na fase 1 ainda não há fila nem banco, mas o formato do evento precisa nascer estável para as fases seguintes. Além disso, o sensor roda em um único event loop: qualquer escrita bloqueante em disco ou stdout atrasa todas as sessões ao mesmo tempo, e um volume alto de eventos não pode tirar o sensor do ar.

## Decisão

- O evento é um objeto JSON com `schema_version`. Esse é o contrato com o restante do pipeline.
- O servidor depende apenas da interface `EventSink` (`emit` e `close`).
- O `QueuedSink` enfileira em uma `asyncio.Queue` limitada. Uma task dedicada esvazia a fila em lotes de até 512 linhas e os entrega a um `BatchWriter`. Com a fila cheia, o evento é descartado e contabilizado em `dropped`.
- Há dois writers. O `JsonlWriter` grava em arquivo ou stdout via `asyncio.to_thread`. O `RedisStreamWriter` (fase 2) faz `XADD` em pipeline e repete com backoff exponencial enquanto o Redis estiver fora.
- O `FanoutSink` compõe os destinos. Cada destino tem a própria fila, então um Redis fora do ar não atrasa o log em arquivo.
- No desligamento, a fila tem até 5 s para esvaziar. O que sobrar é contabilizado no log.

## Alternativas consideradas

- **Escrita síncrona direta:** mais simples, mas bloqueia o loop a cada evento.
- **Backpressure, bloqueando o `emit` quando a fila enche:** preserva todos os eventos, mas deixa um flood degradar o atendimento de todas as sessões.
- **Arquivo JSON com lista:** exige reescrever o arquivo a cada evento, e um arquivo truncado fica ilegível.

## Consequências

- O event loop nunca toca em I/O de arquivo, e a disponibilidade do Redis nunca afeta as respostas Modbus.
- Sob flood extremo, parte dos eventos é perdida, mas a perda é medida e registrada no desligamento.
- Cada linha é independente: uma linha truncada não invalida o arquivo, e `jq` e `pandas` leem o formato direto.
