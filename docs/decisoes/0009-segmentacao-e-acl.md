# 0009: Segmentação de rede e ACL mínima no Redis

**Status:** aceita. Ampliada pela ADR 0012 (redes `web` e `live`, usuário `api`). O plano de produção da última consequência foi revisto pela ADR 0019.

## Contexto

A partir da fase 2, o sensor precisa de uma credencial para publicar no Redis. Ele continua sendo a única peça exposta à internet e deve ser tratado como comprometível.

## Decisão

- **Três redes no compose:**
  - `exposed`: só o sensor, com a porta 502 publicada.
  - `ingest`: interna, sem saída para a internet; reúne sensor, Redis e ingestor.
  - `backend`: interna; reúne ingestor e PostGIS.

  O sensor não tem rota para o PostGIS.
- **ACL do Redis:** o usuário `default` fica desativado. O usuário `sensor` só pode executar `XADD` e `PING`, e só na chave `gridtrap:events`. O usuário `ingestor` acessa `gridtrap:*` com os comandos de consumer group. Cada um tem a própria senha, definida no `.env`.
- Containers com sistema de arquivos somente leitura, `no-new-privileges` e, onde a imagem permite, `cap_drop: ALL`.

## Alternativas consideradas

- **Uma senha única (`requirepass`):** quem tomasse o sensor poderia ler o stream inteiro, apagar chaves ou rodar `FLUSHALL`.
- **Uma rede só:** mais simples, mas o sensor alcançaria o PostGIS diretamente.

## Consequências

- Com o sensor comprometido, o máximo que o atacante consegue é publicar eventos falsos, e esses são barrados pelo contrato Pydantic do ingestor (ADR 0006) ou isolados na dead letter.
- A ADR 0002 continua valendo: a credencial no sensor não dá acesso a nenhum dado.
- As senhas aparecem na linha de comando do Redis dentro do container. Em produção (fase 5), as ACLs passam para um `aclfile` montado como secret, e o tráfego sensor-Redis passa por um túnel cifrado.

## Verificação

Teste executado de dentro do container do sensor, com a credencial dele:

| Tentativa | Resultado |
|---|---|
| `XRANGE gridtrap:events` | NOPERM |
| `KEYS *`, `CONFIG GET *`, `FLUSHALL` | NOPERM |
| `XGROUP DESTROY gridtrap:events ingestors` | NOPERM |
| `XADD outra:chave` | NOPERM (chave fora do padrão permitido) |
| `PING` | permitido |
| TCP para `postgis:5432` | nome não resolve: sem rota |

## Limitações conhecidas

- **Saída para a internet:** o sensor precisa estar numa rede não interna para publicar a porta 502, então ele consegue abrir conexões de saída. Num honeypot de alta interação, esse é o risco clássico de virar ponto de partida contra terceiros. O Compose não consegue bloquear egresso numa rede com porta publicada. Na fase 5, o bloqueio vai para o firewall do host (cadeia `DOCKER-USER` do iptables), liberando apenas o destino do Redis.
- **IP de origem no Docker Desktop:** no Windows e no macOS, a porta publicada passa por um proxy do Docker Desktop, e o sensor enxerga o gateway da rede (`172.x.0.1`) em vez do IP real. Em host Linux, a publicação via DNAT do iptables preserva o IP de origem. Por isso, a coleta real só faz sentido no deploy da fase 5.
