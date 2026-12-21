import "maplibre-gl/dist/maplibre-gl.css";
import {
  AttributionControl,
  Map as MapLibreMap,
  NavigationControl,
  setWorkerUrl,
  type GeoJSONSource,
  type MapGeoJSONFeature,
} from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { useEffect, useRef } from "react";
import type { SourceFeature } from "../api/types";
import { LIVE_TTL_MS, MAP_REFRESH_MS } from "../config";
import type { AttackStore } from "../live/attackStore";
import type { Selection } from "../selection";
import { ATTACK_SOURCE_ID, buildAttackCollection } from "./attackGeoJson";
import { baseStyle, type ProjectionName } from "./basemap";
import type { LonLat } from "./geo";
import { NO_PADDING, overviewZoom, PANEL_PADDING } from "./viewport";
import {
  ATTACK_LAYERS,
  HISTORY_POINTS_LAYER,
  INTERACTIVE_LAYERS,
  LIVE_POINTS_LAYER,
} from "./layers";

// O worker do MapLibre 6 é um módulo separado. Importado com ?url, o Vite o copia para o
// build com hash no nome, e ele é servido pela mesma origem (CSP worker-src 'self' blob:).
setWorkerUrl(workerUrl);

interface AttackMapProps {
  store: AttackStore;
  history: readonly SourceFeature[];
  sensor: LonLat;
  projection: ProjectionName;
  onSelect: (selection: Selection) => void;
}

function selectionFrom(feature: MapGeoJSONFeature): Selection {
  const p = feature.properties as Record<string, unknown>;
  if (p.kind === "live" && typeof p.session_id === "string") {
    return { kind: "session", sessionId: p.session_id };
  }
  if (p.kind === "history") {
    return {
      kind: "location",
      location: {
        events: Number(p.events),
        sources: Number(p.sources),
        severity: String(p.severity),
        city: typeof p.city === "string" ? p.city : null,
        country_code: typeof p.country_code === "string" ? p.country_code : null,
        last_seen: String(p.last_seen),
      },
    };
  }
  return null;
}

export function AttackMap({ store, history, sensor, projection, onSelect }: AttackMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const historyRef = useRef(history);
  const onSelectRef = useRef(onSelect);
  const dirtyRef = useRef(true);
  const readyRef = useRef(false);
  const appliedProjection = useRef(projection);

  useEffect(() => {
    historyRef.current = history;
    dirtyRef.current = true;
  }, [history]);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const container = containerRef.current;
    if (container === null) {
      return;
    }
    // Em telas largas o painel esquerdo cobre parte do mapa; o padding desloca o centro
    // visual para a área livre.
    const wide = window.matchMedia("(min-width: 821px)");
    const padding = () => (wide.matches ? PANEL_PADDING : NO_PADDING);
    const map = new MapLibreMap({
      container,
      style: baseStyle(appliedProjection.current),
      center: [-20, 15],
      zoom: overviewZoom(
        appliedProjection.current,
        container.clientWidth - padding().left,
        container.clientHeight - padding().top,
      ),
      minZoom: 0,
      maxZoom: 9,
      maxPitch: 0,
      dragRotate: false,
      attributionControl: false,
    });
    mapRef.current = map;
    map.addControl(new NavigationControl({ showCompass: false }), "bottom-right");
    map.addControl(
      new AttributionControl({ compact: true, customAttribution: "Natural Earth" }),
      "bottom-left",
    );

    let animating = false;

    const applyPadding = () => {
      map.setPadding(padding());
    };
    applyPadding();
    wide.addEventListener("change", applyPadding);

    // Redesenho em ritmo fixo, desacoplado da chegada de eventos: 100 eventos num segundo
    // custam os mesmos 5 setData que 1 evento. Sem eventos vivos e sem mudança, o ciclo
    // não faz nada.
    const refresh = () => {
      if (!readyRef.current || (!dirtyRef.current && !animating)) {
        return;
      }
      const now = Date.now();
      const live = store.receivedSince(now - LIVE_TTL_MS);
      const source = map.getSource<GeoJSONSource>(ATTACK_SOURCE_ID);
      if (source === undefined) {
        return;
      }
      void source.setData(
        buildAttackCollection({
          history: historyRef.current,
          live,
          now,
          ttlMs: LIVE_TTL_MS,
          sensor,
        }),
      );
      dirtyRef.current = false;
      animating = live.length > 0;
    };

    const unsubscribe = store.subscribeMap(() => {
      dirtyRef.current = true;
    });
    const timer = setInterval(refresh, MAP_REFRESH_MS);

    map.on("load", () => {
      map.addSource(ATTACK_SOURCE_ID, {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      for (const layer of ATTACK_LAYERS) {
        map.addLayer(layer);
      }
      // A projeção pode ter mudado antes do load; aplica a vigente.
      map.setProjection({ type: appliedProjection.current });
      readyRef.current = true;
      dirtyRef.current = true;
      refresh();
    });

    for (const layer of INTERACTIVE_LAYERS) {
      map.on("mouseenter", layer, () => {
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", layer, () => {
        map.getCanvas().style.cursor = "";
      });
    }
    map.on("click", (event) => {
      const [feature] = map.queryRenderedFeatures(event.point, {
        layers: [LIVE_POINTS_LAYER, HISTORY_POINTS_LAYER],
      });
      onSelectRef.current(feature === undefined ? null : selectionFrom(feature));
    });

    return () => {
      clearInterval(timer);
      unsubscribe();
      wide.removeEventListener("change", applyPadding);
      readyRef.current = false;
      mapRef.current = null;
      map.remove();
    };
  }, [store, sensor]);

  useEffect(() => {
    const map = mapRef.current;
    if (map === null || projection === appliedProjection.current) {
      return;
    }
    appliedProjection.current = projection;
    // isStyleLoaded() não serve aqui: ele fica false enquanto o GeoJSON source processa um
    // setData, o que acontece o tempo todo com o feed ao vivo. Antes do load, o handler de
    // load aplica appliedProjection.
    if (readyRef.current) {
      map.setProjection({ type: projection });
      const container = map.getContainer();
      const { left = 0, top = 0 } = map.getPadding();
      const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      map.easeTo({
        zoom: overviewZoom(projection, container.clientWidth - left, container.clientHeight - top),
        duration: reduceMotion ? 0 : 800,
      });
    }
  }, [projection]);

  return (
    <div ref={containerRef} className="attack-map" role="region" aria-label="Mapa de ataques" />
  );
}
