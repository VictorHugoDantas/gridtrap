import { useEffect, useState } from "react";
import type { AttackStore } from "./attackStore";
import { LiveFeedConnection, type FeedState } from "./feedConnection";

export function liveFeedUrl(location: Pick<Location, "protocol" | "host">): string {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/api/v1/live`;
}

/**
 * Abre o feed enquanto o componente estiver montado. Só o estado da conexão passa pelo
 * React (muda poucas vezes); os eventos vão direto para a store.
 */
export function useLiveFeed(store: AttackStore, url: string): FeedState {
  const [state, setState] = useState<FeedState>({ status: "connecting" });

  useEffect(() => {
    const connection = new LiveFeedConnection({
      url,
      onEvent: (event) => {
        store.push(event);
      },
      onState: setState,
    });
    connection.start();
    // Sem este cleanup, cada remontagem (e o StrictMode, que monta duas vezes em
    // desenvolvimento) deixaria um socket órfão reconectando para sempre.
    return () => {
      connection.stop();
    };
  }, [store, url]);

  return state;
}
