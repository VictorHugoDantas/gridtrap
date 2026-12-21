# 0018: Sensor DNP3 com enlace, transporte e aplicação validados camada a camada

**Status:** aceita

## Contexto

O DNP3 (IEEE 1815) domina a automação de distribuição na América do Norte e aparece em concessionárias brasileiras que compraram religadores e RTUs de fabricantes de lá. Diferente do Modbus, ele tem três camadas com regras próprias: enlace com CRC a cada 16 bytes, transporte que fragmenta e remonta, e aplicação com objetos, qualificadores e indicações internas (IIN). Ferramentas de varredura costumam errar justamente nessas bordas, e um honeypot que aceita qualquer coisa denuncia a si mesmo.

## Decisão

- Parser próprio nas três camadas, sem biblioteca de terceiros no servidor, pelos mesmos motivos do ADR 0001.
- **Enlace:** sincronismo 0x05 0x64, cabeçalho de 10 bytes com CRC próprio e blocos de dados de até 16 bytes, cada um seguido do seu CRC. O CRC é o CRC-16/DNP (polinômio refletido 0xA6BC, saída invertida), conferido contra o valor de verificação 0xEA82 de "123456789" nos testes.
- **Descartar ou fechar:** sem sincronismo ou com CRC de cabeçalho errado não há como saber onde começa o próximo quadro, então a conexão fecha. Com CRC errado num bloco de dados, o quadro é descartado sem resposta e a leitura continua, porque o LEN já foi validado pelo CRC do cabeçalho. É o que a norma manda.
- **Endereço de destino:** quadro para outro endereço não recebe resposta, como numa estação real, e vira evento `fingerprint`. Varrer endereços é a forma de achar a estação num link compartilhado. Endereços de broadcast (0xFFFD a 0xFFFF) são processados sem resposta.
- **Funções de enlace:** REQUEST_LINK_STATUS responde LINK_STATUS; RESET e TEST respondem ACK; dados confirmados recebem ACK antes de ir para o transporte; o resto recebe NOT_SUPPORTED.
- **Transporte:** FIR, FIN e sequência de 6 bits. A remontagem tem teto de 2048 bytes, e a resposta é segmentada em pedaços de até 249 bytes.
- **Aplicação:** leitura de classe 0 (integrity poll) devolve entradas binárias, estados das saídas, 11 analógicas e 5 setpoints. Os qualificadores 0x00, 0x01, 0x06, 0x07, 0x08, 0x17 e 0x28 são aceitos; o tamanho de cada objeto é validado antes de qualquer `struct.unpack`. Objeto desconhecido, qualificador inválido e função não suportada voltam com os bits de IIN2 correspondentes, não com silêncio.
- **IIN1.7 (reinício do dispositivo):** começa ligado e só desliga quando o mestre escreve no g80v1 índice 7. Um mestre real faz isso logo após conectar; um script, raramente.
- **Controles:** CROB (g12v1) nos índices 0 (disjuntor), 1 (religamento) e 2 (bloqueio), e saídas analógicas (g41). O select-before-operate exige o mesmo conjunto de objetos, sequência de aplicação seguinte e no máximo 10 s entre os dois; fora disso o status volta NO_SELECT e nada é executado.
- **Reinício:** COLD_RESTART e WARM_RESTART respondem com o tempo de espera (g52v2) e a conexão fecha com `device_restart`, como um equipamento que de fato reinicia.
- **Classificação:** controle no disjuntor ou no bloqueio e pedido de reinício são `critical_command`; outros controles são `write` de severidade alta; WRITE é `write` de severidade média; leitura de atributos do dispositivo (grupo 0) é `fingerprint`; leitura de dados é `read`.

## Alternativas consideradas

- **OpenDNP3 como outstation:** implementação completa e conhecida, mas em C++ com threads próprias. O sensor perderia acesso aos quadros com CRC errado e aos endereços varridos, e ganharia uma dependência nativa grande num processo exposto à internet.
- **Aceitar quadros com CRC errado:** simplifica, mas uma estação real nunca responde a eles. Responder seria a assinatura mais barata de detectar.
- **Executar OPERATE sem SELECT válido:** alguns honeypots fazem isso. Um atacante que conhece o protocolo percebe na hora, e o evento perderia a informação de que o cliente seguiu ou não o procedimento.

## Consequências

- A estação responde no endereço 10 (`GRIDTRAP_DNP3_ADDRESS`). Quem não sabe o endereço precisa varrer, e cada tentativa fica registrada.
- Respostas não solicitadas não são enviadas. Habilitar e desabilitar respostas não solicitadas recebe resposta nula de sucesso, o que é comum em estações configuradas só para polling.
- Requisições em mais de um fragmento de aplicação são registradas como malformadas e não recebem resposta. Nenhum mestre comum precisa delas para os objetos expostos.
