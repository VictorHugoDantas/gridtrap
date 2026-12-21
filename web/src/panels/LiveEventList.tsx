import { useState, useSyncExternalStore } from "react";
import type { AttackStore, LiveSnapshot } from "../live/attackStore";
import { categoryLabel, describePlace, formatTime, protocolLabel, severityLabel } from "../labels";

interface LiveEventListProps {
  store: AttackStore;
  onSelectSession: (sessionId: string) => void;
}

export function LiveEventList({ store, onSelectSession }: LiveEventListProps) {
  const current = useSyncExternalStore(store.subscribeUi, store.getUiSnapshot);
  // Enquanto o ponteiro ou o foco do teclado estiver na lista, ela para de andar: sem isso
  // o item sob o cursor muda entre o movimento e o clique, e abre a sessão errada.
  const [frozen, setFrozen] = useState<LiveSnapshot | null>(null);
  const { recent } = frozen ?? current;
  const freeze = () => {
    setFrozen((previous) => previous ?? current);
  };
  const release = () => {
    setFrozen(null);
  };

  return (
    <section
      className="card live-list"
      aria-labelledby="live-list-title"
      onMouseEnter={freeze}
      onMouseLeave={release}
      onFocus={freeze}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) {
          release();
        }
      }}
    >
      <h2 id="live-list-title">
        Ao vivo
        {frozen !== null && <span className="paused"> · pausado</span>}
      </h2>
      {recent.length === 0 ? (
        <p className="muted">Aguardando eventos do sensor.</p>
      ) : (
        <ol>
          {recent.map(({ event }) => (
            <li key={event.id}>
              <button
                type="button"
                className="event-row"
                onClick={() => {
                  onSelectSession(event.session_id);
                }}
              >
                <span
                  className={`severity-dot severity-${event.severity}`}
                  title={severityLabel(event.severity)}
                />
                <span className="event-main">
                  <span className="event-protocol">{protocolLabel(event.protocol)}</span>
                  <span className="event-category">{categoryLabel(event.category)}</span>
                  {event.function_name !== null && (
                    <code className="event-function">{event.function_name}</code>
                  )}
                </span>
                <span className="event-meta">
                  <span>{event.src_network}</span>
                  <span>{describePlace(event.city, event.country_code)}</span>
                  {event.as_org !== null && <span className="event-as">{event.as_org}</span>}
                </span>
                <time className="event-time" dateTime={event.observed_at}>
                  {formatTime(event.observed_at)}
                </time>
              </button>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
