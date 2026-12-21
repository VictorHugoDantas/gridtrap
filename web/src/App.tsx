import { useCallback, useEffect, useState } from "react";
import { fetchAttackSources, fetchSummary } from "./api/client";
import type { SourceFeature } from "./api/types";
import { usePolling } from "./api/usePolling";
import {
  HISTORY_REFRESH_MS,
  LIVE_BUFFER_CAPACITY,
  LIVE_LIST_LENGTH,
  SENSOR_LOCATION,
  SUMMARY_REFRESH_MS,
  UI_REFRESH_MS,
} from "./config";
import { AttackStore } from "./live/attackStore";
import { liveFeedUrl, useLiveFeed } from "./live/useLiveFeed";
import { AttackMap } from "./map/AttackMap";
import type { ProjectionName } from "./map/basemap";
import { DetailPanel } from "./panels/DetailPanel";
import { Legend } from "./panels/Legend";
import { LiveEventList } from "./panels/LiveEventList";
import { StatusBar } from "./panels/StatusBar";
import { SummaryPanel } from "./panels/SummaryPanel";
import type { Selection } from "./selection";

const NO_HISTORY: readonly SourceFeature[] = [];

export function App() {
  const [store] = useState(
    () => new AttackStore(LIVE_BUFFER_CAPACITY, UI_REFRESH_MS, LIVE_LIST_LENGTH),
  );
  useEffect(
    () => () => {
      store.dispose();
    },
    [store],
  );

  const feed = useLiveFeed(store, liveFeedUrl(window.location));
  const history = usePolling(fetchAttackSources, HISTORY_REFRESH_MS);
  const summary = usePolling(fetchSummary, SUMMARY_REFRESH_MS);
  const [selection, setSelection] = useState<Selection>(null);
  const [projection, setProjection] = useState<ProjectionName>("globe");

  const selectSession = useCallback((sessionId: string) => {
    setSelection({ kind: "session", sessionId });
  }, []);
  const closeDetail = useCallback(() => {
    setSelection(null);
  }, []);
  const toggleProjection = useCallback(() => {
    setProjection((current) => (current === "globe" ? "mercator" : "globe"));
  }, []);

  return (
    <div className="app">
      <AttackMap
        store={store}
        history={history.data?.features ?? NO_HISTORY}
        sensor={SENSOR_LOCATION}
        projection={projection}
        onSelect={setSelection}
      />
      <StatusBar
        store={store}
        feed={feed}
        projection={projection}
        onToggleProjection={toggleProjection}
      />
      <div className="panel-left">
        <SummaryPanel summary={summary.data} failed={summary.failed} />
        <LiveEventList store={store} onSelectSession={selectSession} />
      </div>
      {selection !== null && <DetailPanel selection={selection} onClose={closeDetail} />}
      <Legend />
    </div>
  );
}
