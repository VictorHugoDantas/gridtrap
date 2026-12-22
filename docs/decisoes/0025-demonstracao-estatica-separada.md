# 0025: Demonstração estática, separada do honeypot

**Status:** aceita

## Contexto

O painel escuta só em `127.0.0.1` do host e é acessado por túnel SSH (ADR 0019). Quem conhece o projeto pelo repositório não tem como vê-lo funcionando sem subir o stack. Abrir o painel no mesmo IP do sensor denunciaria o honeypot e daria a quem ataca uma superfície que a RTU simulada não teria.

## Decisão

- Publicar no GitHub Pages uma versão estática do painel, sem servidor, banco ou segredo.
- O código do painel é o mesmo. `web/demo/transport.ts` troca só o transporte: responde às rotas da API no próprio navegador e ocupa o lugar do WebSocket. As respostas passam pela mesma validação do feed real.
- Os ataques são sessões que o sensor registrou e o classificador avaliou, gravadas em `web/demo/recording.json`. Os resumos e as técnicas são os que o sistema produziu.
- As origens são fictícias: redes de `198.18.0.0/15` (RFC 2544) e ASNs de 64496 a 64511 (RFC 5398), que não pertencem a ninguém. Um aviso fixo no topo da página diz que os dados são simulados.
- A demonstração fica fora de `web/src` e do contexto do Docker, então nada dela entra na imagem de produção.
- O CI testa e constrói a demonstração a cada push. A publicação roda só no `main`, com as permissões `pages` e `id-token` restritas ao job que publica.

## Alternativas consideradas

- **Expor o painel do VPS com autenticação ou outro domínio:** mantém dados reais, mas liga o painel ao IP do honeypot e põe uma aplicação web num host que deve ter o mínimo de portas abertas.
- **Publicar o stack completo numa hospedagem gratuita:** exige banco, Redis e processos sempre ativos, e cada serviço público é mais um alvo.
- **Só um vídeo ou GIF:** simples, mas não deixa abrir uma sessão nem ver o detalhe da avaliação.

## Consequências

- Uma mudança no contrato da API precisa ser refletida em `web/demo`. O TypeScript compartilha os tipos com o painel e acusa a diferença no CI.
- Os eventos são espaçados para dar tempo de acompanhar, e a avaliação aparece na hora. No sistema, ela sai depois de 15 minutos de silêncio da origem.
- O GitHub Pages não permite definir cabeçalhos. A CSP vai numa tag `meta`, que não aceita `frame-ancestors`; sem login nem ação sensível na página, o risco de clickjacking é aceitável.
