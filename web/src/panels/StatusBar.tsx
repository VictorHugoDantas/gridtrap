import { useSyncExternalStore } from "react";
import type { AttackStore } from "../live/attackStore";
import type { FeedState } from "../live/feedConnection";
import { formatCount } from "../labels";
import type { ProjectionName } from "../map/basemap";

interface StatusBarProps {
  store: AttackStore;
  feed: FeedState;
  projection: ProjectionName;
  onToggleProjection: () => void;
}

function describeFeed(feed: FeedState): string {
  switch (feed.status) {
    case "open":
      return "Ao vivo";
    case "connecting":
      return "Conectando";
    case "waiting":
      return `Reconectando em ${Math.ceil((feed.retryInMs ?? 0) / 1000)} s`;
    case "stopped":
      return "Desconectado";
  }
}

export function StatusBar({ store, feed, projection, onToggleProjection }: StatusBarProps) {
  const { received } = useSyncExternalStore(store.subscribeUi, store.getUiSnapshot);

  return (
    <header className="status-bar">
      <div className="brand">
        <span className="brand-name">GridTrap</span>
        <span className="brand-tagline">RTU de subestação 13,8 kV exposta na internet</span>
      </div>
      <div className="status-items">
        <span className={`feed-status feed-${feed.status}`} role="status" aria-live="polite">
          {describeFeed(feed)}
        </span>
        <span className="received" title="Eventos recebidos desde que esta página abriu">
          {formatCount(received)} nesta sessão
        </span>
        <button type="button" className="toggle" onClick={onToggleProjection}>
          {projection === "globe" ? "Mapa plano" : "Globo"}
        </button>
      </div>
    </header>
  );
}
