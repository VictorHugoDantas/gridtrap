# 0016: Front servido por nginx na mesma origem da API, com CSP restrita

**Status:** aceita

## Contexto

O painel precisa falar com a API REST e com o WebSocket. A API já verifica o `Origin` (ADR 0010), e o painel exibe dados que vêm de atacantes: nome de função, endereço, valores e país, todos controláveis pela origem do ataque.

## Decisão

- Imagem em dois estágios: build com `node:24-alpine` e `npm ci --ignore-scripts`, e execução em `nginx-unprivileged` (sem root, porta 8080, sistema de arquivos somente leitura e `/tmp` em tmpfs).
- O nginx serve o bundle e faz proxy reverso de `/api/` e `/api/v1/live` para a API. O navegador vê uma origem só, sem CORS. O WebSocket recebe os cabeçalhos `Upgrade`/`Connection` e tempo-limite de 1 h.
- CSP sem `'unsafe-inline'` e sem nenhuma origem externa. `worker-src 'self' blob:` é o mínimo que o MapLibre exige para subir o worker. Também são enviados `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy` e `Cross-Origin-Opener-Policy`.
- Os cabeçalhos ficam num arquivo incluído em cada `location`. No nginx, um `add_header` dentro de uma `location` descarta todos os herdados do bloco `server`.
- `index.html` com `no-cache` e `/assets/` com `immutable`, porque os nomes dos assets levam hash.
- Arquivos `.mjs` servidos como `text/javascript`. O `mime.types` padrão do nginx não conhece a extensão e responderia `application/octet-stream`. Com `nosniff`, o navegador recusaria carregar o worker do MapLibre.
- Sem access log. O painel não autentica ninguém, e guardar o IP de quem o visita não tem uso.
- No código, todo dado vindo da API é renderizado como texto pelo React. Uma regra do ESLint proíbe `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `insertAdjacentHTML` e `setHTML`, e testes renderizam payloads com `<script>` e `<img onerror>` conferindo que viram texto.

## Alternativas consideradas

- **Front e API em origens diferentes, com CORS:** funciona (a API já aceita origens configuradas), mas dobra a superfície de configuração e obriga a CSP a listar a origem da API.
- **Servir o bundle pela própria FastAPI:** um container a menos, mas os workers Python passariam a servir arquivos estáticos e os cabeçalhos de cache e segurança ficariam misturados com a API.
- **CSP com `'unsafe-inline'` para estilos:** o MapLibre não precisa disso desde que o CSS dele seja importado no bundle. Sem a exceção, uma injeção de estilo não tem por onde entrar.

## Consequências

- A porta publicada é só a do nginx, presa ao loopback (`GRIDTRAP_WEB_PORT`). A API continua acessível direto em `GRIDTRAP_API_PORT` para desenvolvimento.
- `GRIDTRAP_ALLOWED_ORIGINS` precisa conter a origem exata que o navegador usa. `localhost` e `127.0.0.1` são origens diferentes.
- O Semgrep do CI roda também as regras `p/typescript`, `p/react` e `p/nginx`.
