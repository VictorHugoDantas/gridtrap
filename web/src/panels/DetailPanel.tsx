import { useEffect, useState } from "react";
import { fetchSession } from "../api/client";
import type { ActivityAssessment, SessionTimeline } from "../api/types";
import {
  assessmentSource,
  categoryLabel,
  describePlace,
  formatCount,
  formatDateTime,
  formatTime,
  intentLabel,
  levelLabel,
  protocolLabel,
  severityLabel,
  techniqueLabel,
} from "../labels";
import type { Selection } from "../selection";

interface DetailPanelProps {
  selection: NonNullable<Selection>;
  onClose: () => void;
}

function ActivitySection({ activity }: { activity: ActivityAssessment }) {
  const scope = `${formatCount(activity.sessions)} ${activity.sessions === 1 ? "sessão" : "sessões"}, ${activity.protocols.map(protocolLabel).join(", ")}`;
  return (
    <section className="assessment" aria-labelledby="assessment-title">
      <h3 id="assessment-title">Avaliação da atividade</h3>
      {activity.status === "classified" && activity.intent !== null ? (
        <>
          <p className={`assessment-intent severity-border-${activity.max_severity}`}>
            {intentLabel(activity.intent)}
          </p>
          {activity.summary !== null && <p className="assessment-summary">{activity.summary}</p>}
          {activity.techniques.length > 0 && (
            <ul className="techniques" aria-label="Técnicas MITRE ATT&CK for ICS">
              {activity.techniques.map((technique) => (
                <li key={technique}>
                  <span className="technique-id">{technique}</span> {techniqueLabel(technique)}
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p className="muted">
          {activity.status === "failed"
            ? "Sem avaliação: a resposta do modelo não passou na validação."
            : "Avaliação pendente."}
        </p>
      )}
      <dl className="facts">
        <div>
          <dt>Atividade</dt>
          <dd>{scope}</dd>
        </div>
        <div>
          <dt>Fonte</dt>
          <dd>{assessmentSource(activity)}</dd>
        </div>
        <div>
          <dt>Sofisticação</dt>
          <dd>{levelLabel(activity.sophistication)}</dd>
        </div>
        <div>
          <dt>Confiança</dt>
          <dd>{levelLabel(activity.confidence)}</dd>
        </div>
      </dl>
    </section>
  );
}

type SessionLoad =
  | { sessionId: string; status: "loading" }
  | { sessionId: string; status: "failed" }
  | { sessionId: string; status: "ready"; timeline: SessionTimeline };

function SessionDetail({ sessionId }: { sessionId: string }) {
  const [load, setLoad] = useState<SessionLoad>({ sessionId, status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchSession(sessionId, controller.signal).then(
      (timeline) => {
        setLoad({ sessionId, status: "ready", timeline });
      },
      () => {
        if (!controller.signal.aborted) {
          setLoad({ sessionId, status: "failed" });
        }
      },
    );
    return () => {
      controller.abort();
    };
  }, [sessionId]);

  // Enquanto a nova sessão carrega, o estado ainda é da anterior.
  if (load.sessionId !== sessionId || load.status === "loading") {
    return <p className="muted">Carregando sessão.</p>;
  }
  if (load.status === "failed") {
    return <p className="muted">Sessão ainda não gravada ou API indisponível.</p>;
  }
  const { timeline } = load;
  return (
    <>
      <dl className="facts">
        <div>
          <dt>Origem</dt>
          <dd>{timeline.src_network}</dd>
        </div>
        <div>
          <dt>Local</dt>
          <dd>{describePlace(null, timeline.country_code)}</dd>
        </div>
        <div>
          <dt>Sistema autônomo</dt>
          <dd>
            {timeline.asn === null ? "Desconhecido" : `AS${timeline.asn} ${timeline.as_org ?? ""}`}
          </dd>
        </div>
        <div>
          <dt>Protocolo</dt>
          <dd>{protocolLabel(timeline.protocol)}</dd>
        </div>
        <div>
          <dt>Início</dt>
          <dd>{formatDateTime(timeline.first_seen)}</dd>
        </div>
      </dl>
      {timeline.activity !== null && <ActivitySection activity={timeline.activity} />}
      <ol className="timeline">
        {timeline.events.map((event) => (
          <li key={event.id} className={`severity-border-${event.severity}`}>
            <div className="timeline-head">
              <time dateTime={event.observed_at}>{formatTime(event.observed_at)}</time>
              <span>{categoryLabel(event.category)}</span>
              <span className="muted">{severityLabel(event.severity)}</span>
            </div>
            {Object.keys(event.details).length > 0 && (
              <pre className="details">{JSON.stringify(event.details, null, 2)}</pre>
            )}
          </li>
        ))}
      </ol>
      {timeline.truncated && (
        <p className="muted">Mostrando os primeiros {timeline.events.length} eventos.</p>
      )}
    </>
  );
}

export function DetailPanel({ selection, onClose }: DetailPanelProps) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const title =
    selection.kind === "session"
      ? `Sessão ${selection.sessionId}`
      : describePlace(selection.location.city, selection.location.country_code);

  return (
    <aside className="card detail" aria-labelledby="detail-title">
      <header>
        <h2 id="detail-title">{title}</h2>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Fechar">
          ×
        </button>
      </header>
      {selection.kind === "session" ? (
        <SessionDetail sessionId={selection.sessionId} />
      ) : (
        <dl className="facts">
          <div>
            <dt>Eventos (24 h)</dt>
            <dd>{formatCount(selection.location.events)}</dd>
          </div>
          <div>
            <dt>Origens distintas</dt>
            <dd>{formatCount(selection.location.sources)}</dd>
          </div>
          <div>
            <dt>Maior severidade</dt>
            <dd>{severityLabel(selection.location.severity)}</dd>
          </div>
          <div>
            <dt>Último evento</dt>
            <dd>{formatDateTime(selection.location.last_seen)}</dd>
          </div>
        </dl>
      )}
    </aside>
  );
}
