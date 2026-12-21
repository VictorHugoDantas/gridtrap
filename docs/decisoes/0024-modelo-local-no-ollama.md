# 0024: Modelo local no Ollama, com técnicas e intenção possível vindas dos passos

**Status:** aceita. Revê as ADRs 0022 (modelo, técnicas e tratamento de erros) e 0023 (rede `llm`).

## Contexto

A ADR 0022 previa uma API de modelo paga. O GridTrap é um projeto de extensão sem orçamento, e as camadas gratuitas olhadas em dezembro de 2026 não serviam: a do Groq caiu para 10 requisições por minuto e 100 por dia, e a do Gemini permite usar os dados enviados para melhorar produtos do Google, com revisão humana. Os dados aqui são tráfego de atacantes, mas continuam sendo o ativo do projeto.

Um modelo pequeno rodando no próprio host resolve custo e privacidade, mas é mais fraco e mais lento. Antes de escolher, os modelos foram medidos no mesmo caminho de produção.

## Benchmark

`classifier/scripts/evaluate_models.py` roda atividades rotuladas pelo `OllamaAssessor`. Todas são casos que as regras mandam para o modelo: abertura de disjuntor por Modbus, IEC 104 e DNP3 (com e sem select-before-operate), troca de pickup, saída analógica, setpoint, reinício a frio, reset de processo, abre e fecha em série, varredura de códigos de função, fuzzer e uma injeção num nome de função que passa no filtro de vocabulário. Temperatura 0, contexto de 8192 tokens, raciocínio desligado, num notebook com i7-11800H, 48 GB de RAM e GTX 1650 de 4 GB.

Rodada 1, 12 casos, com o modelo livre para escolher intenção e técnicas:

| Modelo | Tamanho | JSON válido | Intenção certa | Técnicas certas | Resumo em PT | Tempo médio |
|---|---|---|---|---|---|---|
| qwen3.5:4b | 3,3 GB | 12 | 12 | 2 | 12 | 16,5 s |
| gemma4:e2b | 4,6 GB | 12 | 7 | 2 | 12 | 3,4 s |
| gemma3:4b | 3,4 GB | 11 | 5 | 6 | 11 | 13,9 s |
| qwen3:4b | 2,5 GB | 9 | 6 | 1 | 9 | 13,4 s |
| phi4-mini | 2,5 GB | 7 | 4 | 1 | 2 | 8,0 s |

Rodada final, 13 casos (mais uma atividade com escrita de ajuste seguida de abertura do disjuntor, vista no stack), com técnicas e intenções restringidas como descrito abaixo:

| Modelo | JSON válido | Intenção certa | Tempo médio |
|---|---|---|---|
| qwen3.5:4b | 13 | 13 | 15,6 s |
| gemma4:e2b | 13 | 13 | 3,4 s |
| gemma3:4b | 13 | 13 | 12,9 s |
| qwen3:4b | 13 | 13 | 11,6 s |
| phi4-mini | 13 | 11 | 7,2 s |

Sem GPU, o qwen3.5:4b manteve 12 de 12 na rodada 1, com 38 s em média e 87,5 s no pior caso (a varredura de códigos de função).

## Decisão

- **Ollama no próprio host, com o qwen3.5:4b como padrão.** Foi o único a acertar todas as intenções quando escolhia livremente. Na rodada final, só 2 dos 13 casos ainda deixam as seis intenções em aberto, então ela mede pouco o raciocínio; o caso aberto é justamente o que o modelo vai encontrar de novo. `GRIDTRAP_CLASSIFIER_MODEL` troca o modelo; o gemma4:e2b é a alternativa para host sem GPU, cinco vezes mais rápido e com resumos mais genéricos.
- **Saída restrita na geração.** O campo `format` do `/api/chat` recebe o JSON Schema, e o Ollama só gera tokens que cabem nele. A validação com Pydantic continua no cliente.
- **Técnicas saem dos passos.** Nenhum modelo mapeou o MITRE ATT&CK for ICS de forma útil (o qwen3.5:4b respondia T0814 e T0816 para quase tudo), e técnicas repetidas derrubavam a validação. `techniques_for(digest)` aplica dez critérios fixos sobre categoria, alvo e repetição dos passos, como já acontecia com a severidade. O modelo devolve só intenção, sofisticação, confiança e resumo. Numa avaliação que vem do cache, as técnicas também são recalculadas pelas regras atuais: o cache guarda o que o modelo decidiu, não os fatos.
- **A evidência estreita a intenção.** No stack, uma atividade com escrita do ajuste e abertura do disjuntor saiu como `manipulation`, apesar de o resumo do próprio modelo citar o disjuntor. `allowed_intents(digest)` passa a oferecer só `disruption` quando há comando em disjuntor, religador ou bloqueio, ou pedido de reinício, e só `manipulation` ou `tool_testing` quando há escrita em ajuste de proteção sem comando de controle. O schema da chamada é montado com essa lista, e uma resposta fora dela conta como falha.
- **Erros em dois grupos, adaptados.** Falha de rede, 404 (modelo não baixado) e 5xx só adiam. Outros 4xx, corpo que não é JSON, resposta sem mensagem, resposta cortada em 512 tokens, fora do contrato ou com intenção que contradiz os passos contam como tentativa.
- **Prazo por ciclo.** Nenhuma chamada nova começa depois de `cycle_s`. Em CPU, dez chamadas somariam minutos, e o agrupamento de sessões novas esperaria.
- **Assinatura recalculada nas pendentes.** Uma atividade pendente usa a assinatura da versão atual do prompt na consulta ao cache e na gravação, e a coluna `signature` é atualizada quando ela é concluída.
- **Rede interna.** A rede `llm` passa a ser `internal: true`: classificador e Ollama conversam, mas nenhum alcança a internet. O modelo é baixado à mão pelo job `ollama-pull` (profile `llm`), numa rede separada com saída. O serviço `ollama` roda com sistema de arquivos somente leitura, `cap_drop: ALL`, 8 GB de memória e `OLLAMA_NO_CLOUD=1`. `docker-compose.gpu.yml` reserva a GPU NVIDIA quando existe.

## Alternativas consideradas

- **Camada gratuita do Groq ou do Gemini:** modelos maiores, sem custo de hardware. Limites que mudam sem aviso, e no Gemini os dados enviados podem ser revistos por pessoas.
- **API paga:** melhor resumo, mas exige crédito pré-pago, e o projeto não tem orçamento.
- **Deixar o modelo escolher técnicas e corrigir pelo prompt:** a rodada 1 mostrou que um modelo de 4B não aprende a lista pelo prompt; o resultado seria validação falhando ou técnica errada com cara de certa.
- **Instruir o prompt a tratar disjuntor como interrupção:** já estava na definição e não bastou. Tirar a opção errada do schema não depende do modelo obedecer.
- **gemma4:e2b como padrão:** bem mais rápido, mas errou 5 de 12 intenções quando escolhia livremente.

## Consequências

- O projeto roda sem chave, sem conta e sem custo, e o tráfego do honeypot não sai do host.
- O download do modelo (3,3 GB) é um passo a mais na instalação. Sem ele, as atividades ambíguas ficam pendentes e nada falha.
- Em CPU, cada atividade ambígua leva em média 40 s, e o Ollama precisa de uns 5 GB de RAM livres. Num VPS pequeno, `GRIDTRAP_LLM_CALLS_PER_HOUR=0` deixa só regras e cache.
- O resumo continua com limites conhecidos: anglicismos ("breaker", "feeder"), uma alucinação no reset de processo do IEC 104 (o modelo descreve um rearme do disjuntor) e sofisticação quase sempre `medium`, mesmo em select-before-operate.
- Com intenção e técnicas presas aos passos, o que o modelo ainda decide sozinho é a intenção das atividades sem comando de controle nem escrita de ajuste, a sofisticação, a confiança e o texto.
