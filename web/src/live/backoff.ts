export interface BackoffPolicy {
  baseMs: number;
  maxMs: number;
}

export const DEFAULT_BACKOFF: BackoffPolicy = { baseMs: 1_000, maxMs: 30_000 };

/**
 * Backoff exponencial com "equal jitter": metade do teto é fixa, a outra metade é sorteada.
 *
 * Quando a API reinicia, todos os navegadores perdem a conexão no mesmo instante. Sem
 * sorteio, eles voltariam todos juntos em 1 s, 2 s, 4 s... e cada onda bateria no servidor
 * ao mesmo tempo. A parte fixa garante que o intervalo continue crescendo.
 */
export function backoffDelay(
  attempt: number,
  policy: BackoffPolicy = DEFAULT_BACKOFF,
  random: () => number = Math.random,
): number {
  const ceiling = Math.min(policy.maxMs, policy.baseMs * 2 ** Math.max(attempt, 0));
  return Math.round(ceiling / 2 + random() * (ceiling / 2));
}
