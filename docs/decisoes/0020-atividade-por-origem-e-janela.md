# 0020: Classificar atividades, não sessões nem eventos

**Status:** aceita

## Contexto

Uma sessão é uma conexão TCP. Ferramentas de varredura abrem uma conexão por sonda, e um operador humano costuma reconectar várias vezes enquanto explora: a mesma intenção aparece espalhada em dezenas de sessões, às vezes em protocolos diferentes. Classificar sessão por sessão multiplica o custo e perde o contexto, porque a leitura da identificação numa conexão e a abertura do disjuntor na seguinte só fazem sentido juntas. Classificar evento por evento é ainda pior.

## Decisão

- A unidade classificada é a **atividade**: sessões da mesma origem (`src_ip`) agrupadas em janela temporal. Uma nova atividade começa quando o intervalo desde o fim da anterior passa de `idle_gap` (15 min) ou quando a atividade passaria de `max_span` (6 h).
- Uma atividade também termina ao chegar a 500 sessões. Ela só é fechada quando não pode mais crescer: atingiu um dos tetos ou a origem está em silêncio há `idle_gap`.
- **O lote de leitura é por origem, não por sessão.** Cada ciclo lê até 100 origens que têm algo a fechar (em silêncio, no teto de sessões ou de duração), com no máximo 500 sessões cada. Se uma origem tem mais sessões do que as lidas, o último grupo dela espera o próximo ciclo.
- Cada sessão pertence a no máximo uma atividade (`activity_session.session_id` é chave primária). Gravar a atividade e suas sessões é uma transação só, então um ciclo interrompido não deixa sessão órfã nem atividade duplicada.
- A atividade vira um **resumo canônico** (`ActivityDigest`) de vocabulário fechado: protocolos, faixas de quantidade de sessões e de duração, passos com protocolo, categoria, função, alvo no mapa de registradores e faixa de repetição (comprimidos em sequência), motivos de encerramento e até três prefixos hexadecimais de payload. São no máximo 48 passos, com uma marca de truncamento.
- A severidade da atividade é a maior severidade dos seus eventos, calculada no banco, e não depende de classificação.

## Alternativas consideradas

- **Lote das N sessões mais antigas, com o horizonte recuado até a última lida:** foi a primeira versão. Numa varredura em massa, milhares de origens aparecem no mesmo minuto; nenhuma das N sessões termina `idle_gap` antes do corte, nenhum grupo fecha e cada ciclo relê as mesmas N sessões para sempre. O lote por origem com filtro de "tem algo a fechar" garante progresso a cada ciclo.

- **Classificar cada sessão:** simples, mas uma varredura de mil conexões custaria mil avaliações e nenhuma veria o padrão.
- **Janela fixa (por hora):** corta atividades ao meio na virada da hora e junta atividades distintas na mesma janela.
- **Agrupar por ASN ou /24:** captura botnets distribuídas, mas mistura atores diferentes que compartilham um provedor de nuvem. Fica como evolução possível, sobre o mesmo modelo de dados.

## Consequências

- Uma atividade só é avaliada depois de 15 minutos de silêncio da origem. O painel mostra "Avaliação pendente" enquanto isso.
- Uma origem que nunca para de falar é cortada a cada 6 h, e cada pedaço é avaliado separadamente.
- Os limiares saem do ambiente (`GRIDTRAP_ACTIVITY_IDLE_GAP_S`); a validação local usou 20 s para não esperar 15 minutos.
