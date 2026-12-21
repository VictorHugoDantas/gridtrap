# 0005: Medições em ciclo de varredura com processo de Ornstein-Uhlenbeck

**Status:** aceita

## Contexto

Scanners de ICS e operadores atentos detectam honeypots por medições irrealistas: valores constantes, ruído branco independente a cada leitura (duas leituras seguidas com saltos de vários por cento) ou grandezas que não reagem a comandos.

## Decisão

- O `SubstationDatastore` mantém o estado do alimentador e uma task em background (`run_scan_cycle`) avança esse estado a cada período de varredura. Entre dois ciclos, as leituras devolvem o mesmo snapshot, como os registradores de uma RTU real.
- Cada grandeza segue um processo de Ornstein-Uhlenbeck discretizado por Euler-Maruyama: `x += theta * (mu - x) * dt + sigma * sqrt(dt) * N(0, 1)`. O resultado é um ruído correlacionado no tempo que retorna à média.
- O estado inicial é sorteado da distribuição estacionária (desvio-padrão `sigma / sqrt(2 * theta)`). Sem isso, as primeiras leituras depois da inicialização seriam exatamente nominais.
- A média da carga segue uma curva diária no horário local da subestação (UTC-3). A temperatura do óleo segue um modelo de primeira ordem em função do quadrado da carga.
- Comandos no disjuntor recalculam o snapshot na hora, sem avançar o processo estocástico.

## Alternativas consideradas

- **Ruído uniforme a cada leitura:** trivial, mas detectável por duas leituras seguidas.
- **Replay de séries históricas reais:** mais realista, mas exige dados de terceiros e torna os valores reconhecíveis entre instâncias.

## Consequências

- A amplitude e a dinâmica das grandezas são parametrizadas e testadas: em uma hora simulada, tensão e frequência ficam dentro das faixas adequadas do PRODIST Módulo 8, e o salto entre ciclos consecutivos fica abaixo de 1%.
- O gerador aleatório e o relógio são injetáveis, o que deixa os testes determinísticos.
- A task de varredura é cancelada em `RtuSensor.stop()`.
