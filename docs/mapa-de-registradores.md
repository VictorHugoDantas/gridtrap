# Mapa de registradores e pontos

Equipamento emulado: Voltara RTU 500 (fabricante fictício, ver [ADR 0003](decisoes/0003-fabricante-ficticio.md)), alimentador SE-ALIM-04, 13,8 kV. Numeração das funções de proteção conforme ANSI/IEEE C37.2.

Os três protocolos leem e escrevem o mesmo datastore: um disjuntor aberto por DNP3 aparece aberto no Modbus e é reportado espontaneamente no IEC 104.

## Modbus/TCP

### Coils (funções 0x01, 0x05, 0x0F)

| End. | Ponto | Inicial | Classificação de escrita |
|---|---|---|---|
| 0 | 52: disjuntor do alimentador (1 = fechado) | 1 | `critical_command` |
| 1 | 79: religamento habilitado | 1 | `write` |
| 2 | 86: relé de bloqueio | 0 | `critical_command` |
| 3-15 | reserva | 0 | `write` |

### Discrete inputs (função 0x02)

| End. | Ponto |
|---|---|
| 0 | disjuntor fechado |
| 1 | mola carregada |
| 2 | trip 50/51 |
| 3 | modo remoto |
| 4 | porta do painel aberta |

### Input registers (função 0x04) e holding registers 0-99 (função 0x03)

Somente leitura. Escrita via 0x06, 0x10, 0x16 ou 0x17 retorna a exceção 0x02.

| End. | Grandeza | Escala |
|---|---|---|
| 0, 1, 2 | Vab, Vbc, Vca | V |
| 3, 4, 5 | Ia, Ib, Ic | A x 10 |
| 6 | potência ativa | kW |
| 7 | potência reativa | kvar |
| 8 | fator de potência | x 1000 |
| 9 | frequência | Hz x 100 |
| 10 | estado do disjuntor | 0/1 |
| 11 | temperatura do óleo do transformador | °C x 10 |

### Holding registers 100-199 (funções 0x03, 0x06, 0x10, 0x16, 0x17)

| End. | Ajuste | Padrão |
|---|---|---|
| 100 | pickup 51 fase | 420 A |
| 101 | dial de tempo 51 | 25 (0,25) |
| 102 | pickup 50 fase | 2400 A |
| 103 | pickup 51N | 60 A |
| 104 | tentativas de religamento (79) | 3 |

Elevar o pickup da função 51 acima da corrente de curto do trecho anula a proteção sem nenhuma manobra visível. É um ataque mais discreto que abrir o disjuntor e, por isso, toda escrita em ajuste é classificada como `write` com severidade `high`.

## IEC 60870-5-104

Endereço comum 1 (`GRIDTRAP_IEC104_COMMON_ADDRESS`), IOA de 3 octetos. A interrogação geral devolve os pontos 1001 a 2011; as medições também saem a cada 15 s (COT 1) enquanto a transferência de dados estiver ativa.

### Monitoração

| IOA | Ponto | Tipo |
|---|---|---|
| 1001 | 52: disjuntor | M_DP_NA_1 na interrogação; M_DP_TB_1 (com tempo) quando espontâneo ou retorno de comando |
| 1002 | 79: religamento habilitado | M_SP_NA_1 |
| 1003 | 86: relé de bloqueio | M_SP_NA_1 |
| 1004 | mola carregada | M_SP_NA_1 |
| 1005 | trip 50/51 | M_SP_NA_1 |
| 1006 | modo remoto | M_SP_NA_1 |
| 1007 | porta do painel aberta | M_SP_NA_1 |
| 2001-2003 | Vab, Vbc, Vca (V) | M_ME_NC_1 |
| 2004-2006 | Ia, Ib, Ic (A) | M_ME_NC_1 |
| 2007 | potência ativa (kW) | M_ME_NC_1 |
| 2008 | potência reativa (kvar) | M_ME_NC_1 |
| 2009 | fator de potência | M_ME_NC_1 |
| 2010 | frequência (Hz) | M_ME_NC_1 |
| 2011 | temperatura do óleo (°C) | M_ME_NC_1 |

As medições vão em unidade de engenharia (ponto flutuante), sem a escala dos registradores Modbus.

### Comandos

| IOA | Ponto | Tipos aceitos | Classificação |
|---|---|---|---|
| 3001 | 52: disjuntor | C_SC, C_DC (com e sem tempo), com ou sem seleção | `critical_command` |
| 3002 | 79: religamento | C_SC, C_DC | `write` |
| 3003 | 86: bloqueio | C_SC, C_DC | `critical_command` |
| 4001-4005 | ajustes 100-104 do Modbus, na mesma ordem | C_SE_NB, C_SE_NC (com e sem tempo) | `write` |

Comandos de sistema: C_IC (interrogação), C_CI (contadores), C_RD (leitura de um ponto), C_CS (acerto de relógio), C_RP (reset de processo, `critical_command`) e C_TS_TA_1 (teste).

## DNP3

Estação no endereço 10 (`GRIDTRAP_DNP3_ADDRESS`). A leitura de classe 0 devolve todos os grupos abaixo na variação padrão.

| Grupo | Índice | Ponto |
|---|---|---|
| g1v2 (entrada binária com flags) | 0 | disjuntor fechado |
| | 1 | mola carregada |
| | 2 | trip 50/51 |
| | 3 | modo remoto |
| | 4 | porta do painel aberta |
| | 5 | 86: relé de bloqueio |
| | 6 | 79: religamento habilitado |
| g10v2 (estado da saída binária) e g12v1 (CROB) | 0 | 52: disjuntor (`critical_command`) |
| | 1 | 79: religamento (`write`) |
| | 2 | 86: bloqueio (`critical_command`) |
| g30v5 (analógica, ponto flutuante) | 0-10 | mesma ordem dos IOAs 2001-2011 |
| g40v3 (estado da saída analógica) e g41v1/v2/v3 (comando) | 0-4 | ajustes 100-104 do Modbus |

No CROB, TRIP e LATCH_OFF abrem, CLOSE e LATCH_ON fecham. Atributos do dispositivo (grupo 0, variações 242, 243, 246, 250, 252 e 254) devolvem versão de firmware, modelo, local, descrição e fabricante, e a leitura é classificada como `fingerprint`.

## Modelo de medição

As medições são atualizadas a cada `GRIDTRAP_SCAN_PERIOD` segundos (padrão 1 s). Leituras dentro do mesmo ciclo retornam valores idênticos, como numa RTU real. O estado inicial é sorteado da distribuição estacionária de cada processo, para que um sensor recém-iniciado não responda valores exatamente nominais.

| Grandeza | Modelo |
|---|---|
| tensão por fase | Ornstein-Uhlenbeck em torno de 1,0 pu (theta 0,5; sigma 0,0015) |
| carga | Ornstein-Uhlenbeck em torno de `daily_load_profile`: 0,5 pu às 7h e 1,0 pu às 19h, no horário de Brasília (UTC-3) |
| desequilíbrio entre fases | Ornstein-Uhlenbeck em torno de 1,0 por fase |
| fator de potência | Ornstein-Uhlenbeck em torno de 0,965, limitado entre 0,90 e 0,99 |
| frequência | Ornstein-Uhlenbeck em torno de 60 Hz |
| óleo do transformador | primeira ordem: ambiente + 28 °C x carga², constante de 3 h |

Os testes verificam que, em uma hora simulada, tensão e frequência permanecem dentro das faixas adequadas do PRODIST Módulo 8.
