import { SEVERITIES } from "../api/types";
import { severityLabel } from "../labels";

export function Legend() {
  return (
    <section className="legend" aria-label="Legenda de severidade">
      {SEVERITIES.map((severity) => (
        <span key={severity} className="legend-item">
          <span className={`severity-dot severity-${severity}`} aria-hidden="true" />
          {severityLabel(severity)}
        </span>
      ))}
      <span className="legend-item">
        <span className="sensor-dot" aria-hidden="true" />
        Sensor
      </span>
    </section>
  );
}
