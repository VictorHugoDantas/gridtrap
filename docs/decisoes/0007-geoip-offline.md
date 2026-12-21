# 0007: GeoIP e ASN offline com GeoLite2 em memória

**Status:** aceita

## Contexto

Cada evento precisa de país, cidade, coordenadas e sistema autônomo (ASN) da origem para alimentar o mapa e as estatísticas.

## Decisão

- Usar as bases GeoLite2-City e GeoLite2-ASN (formato MMDB) lidas com `maxminddb` em `MODE_MEMORY`. A consulta é uma busca numa árvore binária em memória, da ordem de microssegundos, sem I/O.
- Cache LRU de 65.536 IPs na frente da busca: scanners repetem o mesmo IP milhares de vezes.
- Endereços não globais (privados, loopback, faixas de documentação) não são consultados. IPv6 mapeado (`::ffff:a.b.c.d`) é normalizado para IPv4 antes da busca.
- As bases são baixadas pelo `geoipupdate` oficial da MaxMind para um volume montado em modo somente leitura no ingestor. Sem as bases, o ingestor grava os eventos sem localização e registra um aviso.
- Os testes geram bases MMDB sintéticas com `mmdb-writer`, sem depender de arquivos da MaxMind.

## Alternativas consideradas

- **API HTTP de GeoIP (ipinfo, ip-api):** enviaria a terceiros a lista de IPs que atacam o sensor, tem limite de taxa e adiciona latência e um ponto de falha externo por evento.
- **`MODE_MMAP`:** usa menos memória residente, mas a primeira consulta de cada página faz I/O de disco dentro do event loop.

## Consequências

- O ingestor não faz nenhuma chamada de rede além de Redis e Postgres.
- A precisão do GeoLite2 em nível de cidade é limitada. O raio de acurácia (`accuracy_radius_km`) é gravado junto, para que o mapa possa representar a incerteza.
- A licença do GeoLite2 exige conta gratuita e atualização periódica das bases.
