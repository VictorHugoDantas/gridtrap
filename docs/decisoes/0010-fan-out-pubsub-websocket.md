# 0010: Feed ao vivo com Redis Pub/Sub entre workers e WebSocket até o navegador

**Status:** aceita

## Contexto

O mapa precisa receber cada evento poucos instantes depois de ele ser capturado. A API roda com vários workers do uvicorn, que são processos separados: um cliente WebSocket fica preso ao worker que aceitou a conexão, e um worker não enxerga os sockets dos outros.

## Decisão

- O ingestor publica cada evento no canal `gridtrap:live`, depois do commit no PostGIS e do `XACK`. Só eventos efetivamente gravados são publicados; os rejeitados pelo banco vão apenas para a dead letter.
- Cada worker mantém um `LiveFeedHub` com uma única inscrição no canal. O Redis entrega a mensagem a todos os workers inscritos, e cada worker repassa apenas aos seus clientes. Nenhum worker sabe dos outros.
- Por mensagem recebida, o hub valida o JSON, troca o IP pela rede mascarada (ADR 0011) e serializa uma única vez. A mesma string vai para todos os clientes.
- Cada cliente tem uma fila limitada (256 mensagens). Cheia, sai a mensagem mais antiga: num mapa ao vivo o evento recente vale mais, e um cliente lento não pode atrasar os outros nem crescer sem limite.
- O envio tem tempo-limite de 5 s. Um cliente que não lê enche o buffer TCP e trava o `send`; vencido o prazo, a conexão é fechada com o código 1008.
- O feed é só de saída. Qualquer dado recebido do cliente fecha a conexão com 1003, e o uvicorn roda com `--ws-max-size 4096`.
- Limite de clientes por worker (500). Acima disso, a conexão é aceita e fechada com 1013 ("tente mais tarde"). Aceitar antes de recusar é intencional, porque o navegador não expõe o status HTTP de um handshake negado, só o close code.
- O cabeçalho `Origin` precisa estar na lista de origens permitidas quando está presente. Origem desconhecida tem o handshake recusado (HTTP 403).
- Se o Redis cair, o hub reconecta com backoff exponencial (0,5 s a 30 s) e o `/ready` responde 503 enquanto o canal estiver fora.

## Alternativas consideradas

- **Pub/Sub também para os eventos de ataque, no lugar do Streams:** descartado. Pub/Sub é fire-and-forget: quem não estiver inscrito no instante da publicação perde a mensagem. Serve para notificação ao vivo, não para o registro de ataques (ADR 0006).
- **Cada worker lendo o Redis Stream com seu próprio consumer group:** daria replay, mas cada worker carregaria o histórico e precisaria repetir o enriquecimento ou guardar estado. O histórico já está no PostGIS e chega pela API REST.
- **Polling da API REST pelo navegador:** simples, mas com latência de segundos e uma consulta ao banco por cliente a cada intervalo.
- **Server-Sent Events:** atenderia um feed só de saída. WebSocket foi escolhido porque a fase 4 pode precisar de filtros enviados pelo cliente, e porque o limite de 6 conexões HTTP/1.1 por domínio atrapalha SSE em várias abas.
- **Um único worker:** eliminaria o fan-out, mas também a capacidade de usar mais de um núcleo e a demonstração do padrão.

## Consequências

- Um worker que estava reconectando ao Redis perde as mensagens desse intervalo. O cliente recupera o histórico pela REST ao reconectar.
- Exigir `Origin` só protege contra páginas de terceiros abertas num navegador. Um script fora do navegador forja o cabeçalho à vontade. Como o feed é público e não usa cookie, o objetivo é evitar que outro site consuma a capacidade do servidor com os visitantes dele, não autenticar clientes.
- O `id` da mensagem ao vivo é o ID do Redis Stream, não o ID serial do banco, porque o lote do ingestor não recebe de volta os IDs gerados.

## Verificação

Stack do compose com `--workers 2` e o simulador de ataque:

| Cenário | Resultado |
|---|---|
| `PUBLISH` no canal | retorna 2: os dois workers inscritos |
| 20 clientes conectados | 7 no worker A, 13 no B (contagem de sockets em `/proc/<pid>/fd`) |
| Ataque simulado com 8 eventos | os 20 clientes receberam os 8 |
| `docker compose restart redis` | os dois workers se reinscreveram em menos de 1 s |
| Mensagem inválida no canal | descartada e contada; as seguintes continuam chegando |

Nos testes automatizados, dois servidores uvicorn reais em portas efêmeras fazem o papel dos workers.
