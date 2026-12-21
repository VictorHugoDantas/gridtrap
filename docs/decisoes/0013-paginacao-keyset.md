# 0013: Paginação keyset em vez de OFFSET

**Status:** aceita

## Contexto

`GET /api/v1/events` lista eventos do mais recente para o mais antigo. A tabela só cresce e recebe inserções o tempo todo, inclusive enquanto alguém pagina.

## Decisão

- A posição na lista é o par `(observed_at, id)` do último item entregue. O cliente recebe esse par num `next_cursor` opaco (base64 URL-safe) e o devolve para pedir a página seguinte.
- A consulta usa comparação de linha: `WHERE (observed_at, id) < ($1, $2) ORDER BY observed_at DESC, id DESC LIMIT n + 1`. O item extra só serve para saber se existe próxima página.
- A migração `0002_keyset_index.sql` cria o índice `(observed_at DESC, id DESC)`, que cobre a ordenação e o desempate, e remove o índice antigo só de `observed_at`, que ficou redundante.
- Na primeira página, o cursor implícito é `(until, 0)`, equivalente a `observed_at < until`. Assim existe uma consulta só, sem SQL montado por concatenação.
- O cursor é validado como entrada hostil: tamanho máximo, base64 válido, data com fuso horário e ID positivo. Cursor adulterado retorna 422.
- Janela de tempo obrigatória, com padrão de 24 h e máximo de 30 dias. Página de até 500 itens.

## Alternativas consideradas

- **`LIMIT/OFFSET`:** a página N obriga o banco a ler e descartar N × limite linhas. Com inserções acontecendo, os itens deslizam entre as páginas e o cliente vê duplicatas ou pula eventos.
- **Cursor só com `observed_at`:** eventos de uma mesma rajada podem ter o mesmo timestamp. Sem o `id` para desempatar, parte deles some na virada de página.
- **Cursor assinado (HMAC):** impediria forjar posições, mas forjar um cursor só dá acesso a dados que já são públicos pelos filtros normais. A validação de formato basta.

## Consequências

- Não existe "ir para a página 7". Para um feed de eventos isso não faz falta; o filtro por janela de tempo cumpre esse papel.
- Os filtros opcionais (`category`, `severity`, `country_code`) usam o padrão `($n IS NULL OR coluna = $n)`. O índice keyset continua guiando a varredura, e os filtros são aplicados sobre ela.
- Um teste de integração insere dois eventos com o mesmo timestamp e percorre todas as páginas com `limit=2`, conferindo que cada evento aparece uma única vez e na ordem certa.
