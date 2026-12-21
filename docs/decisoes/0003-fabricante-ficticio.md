# 0003: Fabricante fictício na identificação do dispositivo

**Status:** aceita

## Contexto

A função 0x2B/0x0E devolve fabricante, código do produto e revisão. Ferramentas como `nmap --script modbus-discover` e os crawlers do Shodan usam esses campos para catalogar equipamentos. Imitar um fabricante real aumentaria a credibilidade, mas usaria a marca de terceiros e poluiria estatísticas públicas sobre aquele fabricante.

## Decisão

Identidade fictícia e verossímil: Voltara Automation, VRTU-500, revisão 3.2.1, com URL no domínio reservado `.example` (RFC 2606). Os campos ficam no `DeviceIdentity`, que é configurável.

## Alternativas consideradas

- **Fabricante real:** é o padrão dos templates do Conpot, mas foi descartado por questões de marca e de ética.
- **Não implementar 0x2B:** o sensor perderia o evento mais indicativo de interesse específico em OT.

## Consequências

- A função continua gerando eventos `fingerprint`.
- Um analista experiente pode estranhar o fabricante. O alvo de observação é a varredura em massa, não um operador dedicado.
