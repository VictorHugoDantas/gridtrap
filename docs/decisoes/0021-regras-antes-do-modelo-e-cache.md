# 0021: Regras determinísticas antes do modelo e cache por assinatura de comandos

**Status:** aceita

## Contexto

A maior parte do tráfego de um honeypot exposto é repetitiva: varreduras de porta, scanners HTTP batendo na porta 502, buscadores de dispositivos lendo a identificação do equipamento. Mandar isso para um modelo de linguagem gasta dinheiro sem acrescentar nada, e o resultado varia de chamada para chamada onde uma regra daria sempre a mesma resposta.

## Decisão

- **Regras primeiro.** Quatro regras cobrem os casos óbvios, na ordem:
  - `port_scan`: só conexões, sem nenhuma requisição de protocolo;
  - `non_ics_probe`: só bytes que não formam quadro do protocolo da porta;
  - `identification`: identificação do equipamento e no máximo alguns pontos lidos, sem escrita;
  - `enumeration`: só leituras, repetidas ou espalhadas.

  Qualquer escrita, comando crítico, função inválida ou mistura de quadro malformado com requisição válida vai para o modelo.
- **Assinatura.** A assinatura é o SHA-256 da versão do prompt concatenada ao JSON canônico do resumo (chaves ordenadas, sem espaços). IP, horários e contagens exatas ficam fora: duas origens que executam o mesmo roteiro geram a mesma assinatura.
- **Cache.** Antes de chamar o modelo, a assinatura é procurada em `assessment_cache`; um acerto incrementa `hits` e reaproveita a avaliação com fonte `cache`. A procura se repete imediatamente antes de cada chamada, porque outra atividade do mesmo lote pode ter preenchido o cache.
- **Versão do prompt na assinatura.** Mudar o prompt ou o vocabulário invalida o cache inteiro sem migração.
- A fonte de cada avaliação (`rules`, `cache` ou `llm`) é gravada e mostrada no painel.

## Alternativas consideradas

- **Só o modelo:** mais uniforme, mas o custo cresce com o volume de varreduras, que é justamente o tráfego menos interessante.
- **Só regras:** zero custo, mas não descreve uma sequência nova de comandos, que é o caso que vale a pena estudar.
- **Cache por similaridade (embeddings):** pegaria variações pequenas do mesmo roteiro, mas troca uma igualdade auditável por um limiar arbitrário e uma dependência a mais.

## Consequências

- Na validação local, todas as atividades de varredura e identificação foram resolvidas por regra; só a sessão com escrita e comando crítico ficou para o modelo.
- O vocabulário fechado é o que faz o cache funcionar: um campo de texto livre no resumo deixaria cada assinatura única.
- Uma regra errada classifica errado de forma consistente. Os testes de regras cobrem cada fronteira (por exemplo, a quarta leitura distinta já não é "identificação").
