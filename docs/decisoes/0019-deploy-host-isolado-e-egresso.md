# 0019: Deploy em host Linux isolado, com egresso do sensor bloqueado no iptables

**Status:** aceita. Revisa as consequências de produção previstas na ADR 0009.

## Contexto

Até a fase 4, tudo rodava em Docker Desktop. Para receber tráfego real, o sensor precisa de um IP público, e isso traz três problemas que não aparecem em desenvolvimento:

- O IP de origem precisa chegar intacto ao sensor; sem ele, GeoIP, ASN e mapa perdem sentido.
- A rede `exposed` precisa ser uma bridge comum para publicar portas, e toda bridge comum tem rota para a internet. Um sensor comprometido poderia baixar ferramentas ou atacar terceiros a partir do IP do honeypot.
- O mesmo IP não pode expor nada que uma RTU não exporia, como painel web ou SSH aberto ao mundo.

## Decisão

- **Host Linux dedicado (VPS), Docker Engine nativo.** No Docker Desktop, o tráfego passa por uma VM e o sensor vê o gateway em vez do cliente.
- **`userland-proxy: false` no `daemon.json`.** Com o proxy de userland, a conexão publicada chega ao container vinda do próprio host. Sem ele, o DNAT do iptables entrega o pacote com o IP original. O mesmo arquivo liga `no-new-privileges`, `live-restore` e rotação de logs.
- **IPs fixos no compose.** Sensor em 10.230.10.10 (`exposed`) e 10.230.11.10 (`ingest`), Redis em 10.230.11.20. A alocação dinâmica fica restrita à metade alta de cada /24 (`ip_range`), para que nenhum outro container herde um endereço usado nas regras.
- **Bloqueio de egresso em `deploy/firewall/sensor-egress.sh`.** Uma cadeia própria deixa passar respostas de conexões já estabelecidas (o tráfego dos atacantes) e conexões novas só para Redis:6379; o resto é registrado com limite de taxa e descartado. O desvio entra na `DOCKER-USER`, que o Docker nunca reescreve e que cobre o tráfego para fora e entre containers, e na `INPUT`, que cobre o tráfego do container para o próprio host.
- **`br_netfilter` carregado pelo script.** Sem ele, pacotes entre containers da mesma bridge não passam pelo iptables, e o sensor alcançaria o ingestor na rede `ingest` mesmo com a regra.
- **Unidade systemd** (`gridtrap-sensor-egress.service`) presa ao `docker.service` (`PartOf`), para reaplicar as regras sempre que o Docker reiniciar.
- **Só IPv4.** Os IPs fixos e as regras são IPv4; o firewall do provedor fecha o IPv6. Um honeypot com regras só de IPv4 e IPv6 aberto teria o bloqueio contornado.
- **Painel por túnel SSH.** API e nginx continuam presos ao loopback. O SSH aceita só o IP do administrador, no firewall do provedor.
- **Prova no CI.** O job `egress` sobe Redis e sensor num runner Linux, confirma que antes da regra o sensor alcança a internet, aplica o script e confirma que depois só o Redis responde, enquanto uma requisição Modbus de fora continua funcionando.

## Alternativas consideradas

- **`network_mode: host` no sensor:** preserva o IP, mas tira o isolamento de rede do container e deixa o sensor ver todas as interfaces do host.
- **Rede `exposed` com `internal: true`:** bloquearia o egresso de graça, mas redes internas não publicam portas.
- **Regras na cadeia `FORWARD` ou `DOCKER`:** o Docker reescreve essas cadeias ao reiniciar ou ao recriar redes. A `DOCKER-USER` existe justamente para regras do operador.
- **Proxy de saída com lista de destinos:** só faria sentido se o sensor precisasse falar com mais de um serviço. Com um destino só, uma regra de iptables é menor e mais fácil de auditar.
- **Túnel cifrado entre sensor e Redis (previsto na ADR 0009):** necessário quando sensor e Redis ficam em máquinas diferentes. No host único, esse tráfego não sai da bridge local, e o túnel só acrescentaria uma peça para manter.

## Consequências

- Com o sensor comprometido, o atacante fica preso a falar com o Redis, onde a ACL só permite `XADD` numa chave (ADR 0009).
- As senhas do Redis continuam na linha de comando do container. No host único, quem consegue ler isso (`docker inspect`) já é root no host, então o `aclfile` previsto na ADR 0009 não reduziria a exposição.
- Sensores em mais de uma máquina exigiriam voltar ao túnel cifrado até o Redis e trocar os IPs fixos por regras por interface.
- O bloqueio não pode ser testado no Docker Desktop. A verificação fica no CI e no roteiro do `docs/DEPLOY.md`.
