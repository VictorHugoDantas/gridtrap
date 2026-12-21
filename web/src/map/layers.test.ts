import { describe, expect, it } from "vitest";
import { ATTACK_SOURCE_ID } from "./attackGeoJson";
import { baseStyle, borders, land } from "./basemap";
import { ATTACK_LAYERS, INTERACTIVE_LAYERS } from "./layers";

describe("camadas de ataque", () => {
  it("todas leem do mesmo GeoJSON source", () => {
    const sources = new Set(
      ATTACK_LAYERS.map((layer) => ("source" in layer ? layer.source : null)),
    );
    expect([...sources]).toEqual([ATTACK_SOURCE_ID]);
  });

  it("usam só camadas WebGL nativas", () => {
    const types = new Set(ATTACK_LAYERS.map((layer) => layer.type));
    expect([...types].sort()).toEqual(["circle", "heatmap", "line"]);
  });

  it("camadas clicáveis existem", () => {
    const ids = ATTACK_LAYERS.map((layer) => layer.id);
    for (const id of INTERACTIVE_LAYERS) {
      expect(ids).toContain(id);
    }
  });
});

describe("mapa base", () => {
  it("vem empacotado, sem URL externa de tiles ou fontes", () => {
    const style = baseStyle("globe");
    expect(style.projection).toEqual({ type: "globe" });
    expect(style.glyphs).toBeUndefined();
    expect(style.sprite).toBeUndefined();
    expect(JSON.stringify(style.sources)).not.toMatch(/https?:/);
  });

  it("tem terra e fronteiras a partir do Natural Earth", () => {
    expect(land.features.length).toBeGreaterThan(0);
    expect(borders.type).toBe("MultiLineString");
    expect(borders.coordinates.length).toBeGreaterThan(100);
  });
});
