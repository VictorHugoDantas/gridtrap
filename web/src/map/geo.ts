export type LonLat = [number, number];

const RAD = Math.PI / 180;
type Vector = [number, number, number];

function toVector([lon, lat]: LonLat): Vector {
  const phi = lat * RAD;
  const lambda = lon * RAD;
  return [Math.cos(phi) * Math.cos(lambda), Math.cos(phi) * Math.sin(lambda), Math.sin(phi)];
}

function toLonLat([x, y, z]: Vector): LonLat {
  return [Math.atan2(y, x) / RAD, Math.atan2(z, Math.hypot(x, y)) / RAD];
}

/**
 * Arco de círculo máximo (a menor rota sobre a esfera) entre dois pontos, por interpolação
 * esférica (slerp) dos vetores unitários. Uma linha reta em lon/lat no mapa de Mercator não
 * é o caminho mais curto; o arco é, e é o que dá a curvatura característica dos mapas de
 * rotas aéreas.
 */
export function greatCircle(from: LonLat, to: LonLat, segments = 64): LonLat[] {
  const a = toVector(from);
  const b = toVector(to);
  const dot = Math.min(1, Math.max(-1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]));
  const omega = Math.acos(dot);
  // Pontos coincidentes não têm arco; antípodas têm infinitos. Nos dois casos não há rota
  // única, então a linha vira um segmento simples.
  if (omega < 1e-9 || Math.PI - omega < 1e-9) {
    return [from, to];
  }
  const sinOmega = Math.sin(omega);
  const points: LonLat[] = [];
  for (let i = 0; i <= segments; i += 1) {
    const t = i / segments;
    const wa = Math.sin((1 - t) * omega) / sinOmega;
    const wb = Math.sin(t * omega) / sinOmega;
    points.push(toLonLat([wa * a[0] + wb * b[0], wa * a[1] + wb * b[1], wa * a[2] + wb * b[2]]));
  }
  points[0] = from;
  return unwrapLongitudes(points);
}

/**
 * Remove os saltos de 360 graus ao cruzar o antimeridiano. Um arco de Tóquio a São Paulo
 * pelo Pacífico passaria de 179 para -179 e o MapLibre desenharia uma linha atravessando o
 * mapa inteiro. Com longitudes contínuas (179, 181, ...) ele desenha o trecho certo e repete
 * nas cópias laterais do mundo.
 */
export function unwrapLongitudes(points: LonLat[]): LonLat[] {
  const result: LonLat[] = [];
  let previous: number | null = null;
  for (const [lon, lat] of points) {
    let adjusted = lon;
    if (previous !== null) {
      adjusted += 360 * Math.round((previous - lon) / 360);
    }
    result.push([adjusted, lat]);
    previous = adjusted;
  }
  return result;
}
