import { useEffect, useState } from "react";

export interface PollingState<T> {
  data: T | null;
  failed: boolean;
}

/**
 * Busca imediata e repetida a cada `intervalMs`. A requisição em andamento é abortada na
 * desmontagem, para que uma resposta atrasada não escreva em estado de um componente que
 * já saiu da tela.
 */
export function usePolling<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  intervalMs: number,
): PollingState<T> {
  const [state, setState] = useState<PollingState<T>>({ data: null, failed: false });

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      try {
        const data = await fetcher(controller.signal);
        setState({ data, failed: false });
      } catch (error) {
        if (!controller.signal.aborted) {
          setState((previous) => ({ data: previous.data, failed: true }));
          console.warn("falha ao consultar a API", error);
        }
      }
    };
    void load();
    const timer = setInterval(() => void load(), intervalMs);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [fetcher, intervalMs]);

  return state;
}
