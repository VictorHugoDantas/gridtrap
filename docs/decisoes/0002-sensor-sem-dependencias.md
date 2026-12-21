# 0002: Sensor com dependências mínimas e sem enriquecimento

**Status:** aceita (revisada na fase 2)

## Contexto

O sensor é o componente alcançável a partir da internet. Cada biblioteca instalada nele amplia a superfície de ataque e a exposição a comprometimentos na cadeia de suprimentos.

## Decisão

1. O núcleo do sensor (protocolo, datastore, servidor, eventos) usa apenas a biblioteca padrão do Python.
2. A única dependência de runtime é o cliente `redis`, declarado como extra opcional (`gridtrap-sensor[redis]`) e importado só quando `GRIDTRAP_REDIS_URL` está definido. Sem ele, o sensor funciona gravando em JSON Lines.
3. O sensor não faz enriquecimento: nada de GeoIP, ASN, banco de dados ou LLM. Ele registra o fato bruto e a classificação por regra, e o resto acontece no ingestor.

## Alternativas consideradas

- **Enriquecer no sensor:** os eventos sairiam completos, mas o sensor passaria a carregar bases de dados e credenciais na máquina exposta e ficaria mais pesado por conexão.
- **Cliente RESP próprio para evitar a dependência do `redis`:** o protocolo é simples, mas reimplementar pipeline, reconexão e timeouts traria mais risco do que uma biblioteca madura e auditada pelo `pip-audit`.

## Consequências

- A única credencial no sensor é a do usuário Redis `sensor`, que só pode executar `XADD` em uma chave (ADR 0009). Não há credencial de banco nem chave de API.
- Vários sensores podem alimentar um único backend.
- O pipeline precisa de um ingestor dedicado para completar os eventos.
