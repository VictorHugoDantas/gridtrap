# 0001: Parser Modbus próprio no servidor

**Status:** aceita

## Contexto

O valor de um honeypot está no tráfego anômalo: quadros com protocol id errado, length inconsistente, funções inexistentes, HTTP ou TLS chegando na porta 502, sessões cortadas no meio do PDU. O servidor do pymodbus trata esses casos internamente e não expõe os bytes originais para registro.

## Decisão

O servidor usa um parser próprio (`modbus/protocol.py`), escrito a partir da Modbus Application Protocol Specification V1.1b3, sobre `asyncio.start_server`. O pymodbus (>= 3.6, API assíncrona) entra apenas como dependência de desenvolvimento, no papel de cliente independente nos testes de interoperabilidade e no script de ataque de referência.

## Alternativas consideradas

- **Servidor assíncrono do pymodbus com hooks de trace:** menos código, mas sem acesso a quadros rejeitados antes do decoder e com uma dependência grande na superfície exposta.
- **Conpot:** cobre vários protocolos, mas é configurado por templates XML e não permite modelar o comportamento elétrico do alimentador.

## Consequências

- Cada byte recebido pode ser registrado, inclusive o que não é Modbus.
- O teste com o cliente pymodbus valida o parser contra uma implementação independente.
- O parser fica sob responsabilidade do projeto. A mitigação é ter testes por função, incluindo os exemplos numéricos da própria especificação (por exemplo, o 0x16 da seção 6.16).
- Funções não implementadas respondem com a exceção 0x01, que é o comportamento de uma RTU real sem suporte a elas.
