import type { ProjectionName } from "./basemap";

export const PANEL_PADDING = { left: 380, top: 60, right: 0, bottom: 0 };
export const NO_PADDING = { left: 0, top: 0, right: 0, bottom: 0 };

/**
 * Zoom da visão geral para cada projeção, a partir da área livre do mapa.
 * - Globo: no zoom 1,3 o diâmetro é de cerca de 360 px e cada nível de zoom dobra esse
 *   tamanho; o alvo é ocupar 3/4 da altura.
 * - Mercator: o mundo inteiro tem 512 px de largura no zoom 0; o alvo é caber na largura.
 */
export function overviewZoom(projection: ProjectionName, width: number, height: number): number {
  const zoom =
    projection === "globe"
      ? 1.3 + Math.log2((0.75 * Math.max(height, 300)) / 360)
      : Math.log2(Math.max(width, 320) / 512);
  return Math.min(3, Math.max(0, zoom));
}
