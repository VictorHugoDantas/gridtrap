# 0015: Estado ao vivo fora do React e reconexão com backoff

**Status:** aceita

## Contexto

O feed ao vivo pode entregar dezenas de mensagens por segundo. Se cada mensagem virasse um `setState`, a árvore inteira renderizaria a cada evento. E se os eventos fossem acumulados num array no estado, a memória cresceria sem limite numa aba aberta por dias. A conexão também cai: a API reinicia, o worker está cheio ou a rede oscila.

## Decisão

- `AttackStore` é uma classe comum, criada uma vez por `useState(() => new AttackStore(...))`. Ela guarda os eventos num `RingBuffer` de 500 posições: o mais antigo é sobrescrito, e a memória fica constante.
- Cada consumidor lê no seu ritmo:
  - o mapa recebe um aviso a cada evento, só marca uma flag e redesenha no próprio laço de 200 ms;
  - os painéis React leem por `useSyncExternalStore`, e o snapshot é refeito no máximo a cada 500 ms.
- A lista ao vivo congela enquanto o ponteiro ou o foco do teclado está sobre ela, com o aviso "pausado". Sem isso, o item sob o cursor muda entre o movimento e o clique.
- `LiveFeedConnection` cuida do WebSocket sem depender do React:
  - backoff exponencial com *equal jitter*: metade do intervalo é fixa e a outra metade é sorteada. O intervalo começa em 1 s e vai até 30 s;
  - a contagem de tentativas zera quando a conexão abre;
  - os fechamentos 1013 (worker cheio) e 1008 (cliente lento) esperam pelo menos 15 s, porque o servidor pediu para o cliente esperar;
  - `stop()` desliga os handlers antes de fechar com 1000. Um `onclose` de socket antigo é ignorado.
- O hook `useLiveFeed` cria a conexão no `useEffect` e chama `stop()` no cleanup. Com `StrictMode`, a montagem dupla do desenvolvimento não deixa socket órfão.
- Toda mensagem passa por `parseLiveEvent`, que confere tipos, enums e faixas de coordenada. Mensagem inválida é contada e descartada.

## Alternativas consideradas

- **Redux, Zustand ou Context com o array de eventos:** resolvem o compartilhamento, não a frequência. Qualquer componente inscrito renderizaria a cada evento.
- **Backoff exponencial sem jitter:** quando a API reinicia, todos os navegadores caem juntos e voltariam todos juntos em 1 s, 2 s, 4 s. Cada onda chegaria ao servidor no mesmo instante.
- **Full jitter (sorteio entre zero e o teto):** espalha melhor, mas pode sortear perto de zero várias vezes seguidas. O equal jitter garante que o intervalo cresça.

## Consequências

- O que aparece na lista está atrasado até 500 ms em relação ao mapa. Para um painel humano, a diferença não é perceptível.
- O estado de conexão aparece na barra superior ("Conectando", "Ao vivo", "Reconectando em N s"). Um teste confere que, depois do unmount, nenhuma reconexão é agendada.
- A lógica da conexão e do store é testada com relógio falso e um `FakeSocket`, sem navegador.
