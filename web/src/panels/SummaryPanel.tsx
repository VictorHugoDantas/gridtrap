import type { StatsSummary } from "../api/types";
import { categoryLabel, formatCount, intentLabel, protocolLabel } from "../labels";

interface SummaryPanelProps {
  summary: StatsSummary | null;
  failed: boolean;
}

export function SummaryPanel({ summary, failed }: SummaryPanelProps) {
  if (summary === null) {
    return (
      <section className="card" aria-labelledby="summary-title">
        <h2 id="summary-title">Últimas 24 horas</h2>
        <p className="muted">{failed ? "API indisponível." : "Carregando."}</p>
      </section>
    );
  }
  const peak = Math.max(1, ...summary.by_category.map((bucket) => bucket.events));

  return (
    <section className="card" aria-labelledby="summary-title">
      <h2 id="summary-title">Últimas 24 horas</h2>
      <dl className="totals">
        <div>
          <dt>Eventos</dt>
          <dd>{formatCount(summary.events)}</dd>
        </div>
        <div>
          <dt>Origens</dt>
          <dd>{formatCount(summary.sources)}</dd>
        </div>
        <div>
          <dt>Sessões</dt>
          <dd>{formatCount(summary.sessions)}</dd>
        </div>
      </dl>

      {summary.by_protocol.length > 0 && (
        <ul className="protocol-split" aria-label="Eventos por protocolo">
          {summary.by_protocol.map((bucket) => (
            <li key={bucket.key}>
              <span>{protocolLabel(bucket.key)}</span>
              <span className="protocol-count">{formatCount(bucket.events)}</span>
            </li>
          ))}
        </ul>
      )}

      {summary.by_intent.length > 0 && (
        <ul className="protocol-split intent-split" aria-label="Atividades por intenção">
          {summary.by_intent.map((bucket) => (
            <li key={bucket.key}>
              <span>{intentLabel(bucket.key)}</span>
              <span className="protocol-count">{formatCount(bucket.activities)}</span>
            </li>
          ))}
        </ul>
      )}

      {summary.by_category.length > 0 && (
        <ul className="bars" aria-label="Eventos por categoria">
          {summary.by_category.map((bucket) => (
            <li key={bucket.key}>
              <span className="bar-label">{categoryLabel(bucket.key)}</span>
              <span className="bar-track" aria-hidden="true">
                <span
                  className={`bar-fill category-${bucket.key}`}
                  style={{ width: `${(100 * bucket.events) / peak}%` }}
                />
              </span>
              <span className="bar-value">{formatCount(bucket.events)}</span>
            </li>
          ))}
        </ul>
      )}

      <div className="rankings">
        <div>
          <h3>Países</h3>
          {summary.top_countries.length === 0 ? (
            <p className="muted">Sem dados.</p>
          ) : (
            <ol>
              {summary.top_countries.map((bucket) => (
                <li key={bucket.key}>
                  <span>{bucket.key}</span>
                  <span>{formatCount(bucket.events)}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
        <div>
          <h3>Sistemas autônomos</h3>
          {summary.top_asns.length === 0 ? (
            <p className="muted">Sem dados.</p>
          ) : (
            <ol>
              {summary.top_asns.map((bucket) => (
                <li key={bucket.asn}>
                  <span title={bucket.as_org ?? undefined}>
                    AS{bucket.asn} {bucket.as_org}
                  </span>
                  <span>{formatCount(bucket.events)}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
    </section>
  );
}
