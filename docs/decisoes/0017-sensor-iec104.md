# 0017: Sensor IEC 60870-5-104 com máquina de estados APCI própria

**Status:** aceita

## Contexto

O IEC 104 é o protocolo de telecontrole mais usado entre centros de operação e subestações fora dos Estados Unidos. Scanners como o `nmap` (script `iec-identify`) e ferramentas de ataque como as usadas contra a rede ucraniana em 2016 (Industroyer) falam o protocolo de verdade: abrem a sessão com STARTDT, mandam interrogação geral e comandos com causa de transmissão correta. Uma estação que só devolve bytes fixos é descoberta no primeiro quadro fora do roteiro.

A RTU já existe como `SubstationDatastore` (fase 1) e é servida em Modbus. O IEC 104 precisa expor os mesmos pontos, com o mesmo estado.

## Decisão

- Parser próprio, como no Modbus (ADR 0001). A lib60870 (via pacote `c104`) entra só como cliente nos testes, para provar interoperabilidade com uma implementação de referência.
- **APCI:** byte 0x68, comprimento entre 4 e 253 validado antes de ler o corpo, quatro octetos de controle. O formato sai dos bits menos significativos: I (numerado), S (só confirmação) e U (STARTDT, STOPDT, TESTFR, cada um com act/con).
- **Máquina de estados:** a conexão nasce em STOPPED. Só quadros U são aceitos até o STARTDT act. Quadro I antes disso encerra a conexão, como faz a lib60870. STOPDT descarta a fila de saída.
- **Janela k/w e t1:** N(S) e N(R) de 15 bits. No máximo k=12 quadros I sem confirmação; confirmação com quadro S depois de w=8 recebidos ou no primeiro tick ocioso. Se o cliente não confirmar em t1=15 s, a conexão fecha. N(R) que confirma quadro nunca enviado e N(S) fora de sequência também fecham, porque a norma não prevê recuperação para esses casos.
- **Fila de saída limitada:** cliente que pede dados e nunca confirma enche a janela. Passadas 64 ASDUs na fila, a conexão fecha com `send_window_stalled`. Sem esse limite, um cliente lento faria a memória do sensor crescer.
- **ASDU:** COT de 2 octetos, endereço comum de 2 e IOA de 3 (perfil padrão do 104). Suportados: comandos simples e duplos, setpoints escalonado e em ponto flutuante (com e sem tempo) e os comandos de sistema C_IC, C_CI, C_RD, C_CS, C_RP e C_TS_TA_1. O setpoint normalizado, o comando de passo e o bitstring são registrados como `write` e recusados com COT 44.
- **Respostas negativas pela norma:** tipo desconhecido volta com COT 44, causa desconhecida com 45, endereço comum desconhecido com 46 e IOA desconhecido com 47. O endereço comum de broadcast (0xFFFF) só é aceito nos comandos de sistema que a norma permite, e a resposta leva o endereço da própria estação.
- **Três fluxos de dados:** interrogação geral (COT 20) com o disjuntor como ponto duplo e os demais estados como pontos simples em sequência (SQ=1); medições cíclicas (COT 1) a cada 15 s enquanto STARTED; mudança espontânea do disjuntor (COT 3, com tempo CP56) quando o estado muda por outro protocolo. Depois de um comando da própria sessão, o retorno vai com COT 11 (informação de retorno de comando remoto).
- **Classificação:** comando no disjuntor ou no bloqueio e reset de processo (C_RP) são `critical_command`; setpoint e outros comandos são `write`; acerto de relógio é `write` com severidade média; interrogação e leitura são `read`. Quadros U são `connection`.

## Alternativas consideradas

- **Servidor com a lib60870 ou o c104:** resolveria o protocolo, mas o sensor passaria a depender de uma biblioteca C com threads próprias e callbacks síncronos, fora do event loop. Também perderia acesso aos quadros brutos e aos erros de sequência, que são justamente o que diferencia um cliente legítimo de uma ferramenta improvisada.
- **Responder só ao STARTDT e à interrogação:** cobre o `nmap`, mas qualquer cliente que mande um comando ou espere medições cíclicas percebe a estação vazia.
- **Ignorar erros de sequência:** deixaria a sessão mais tolerante, mas nenhuma estação real faz isso, e a tolerância vira assinatura de honeypot.

## Consequências

- Um disjuntor aberto via Modbus aparece como evento espontâneo para quem está conectado em IEC 104. A coerência entre protocolos vem de todos lerem o mesmo `SubstationDatastore`.
- O c104 associa um único tipo por IOA. Como a interrogação usa M_DP_NA_1 e o retorno de comando usa M_DP_TB_1 (com tempo), o cliente de teste pode mostrar o ponto 1001 com o valor da primeira leitura. Está de acordo com a norma; é uma limitação do cliente.
- Os parâmetros k, w e t1 são os padrões da norma e não são configuráveis. Mudar esses valores sem motivo seria mais uma diferença detectável.
