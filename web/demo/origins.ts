export interface Origin {
  network: string;
  city: string;
  country: string;
  asn: number;
  asOrg: string;
  longitude: number;
  latitude: number;
}

// Nenhuma origem existe: 198.18.0.0/15 é reservado para testes de desempenho (RFC 2544) e os
// ASNs 64496 a 64511, para documentação (RFC 5398). As cidades só espalham os pontos no mapa.
export const ORIGINS: readonly Origin[] = [
  origin(1, "Amsterdã", "NL", 4.9, 52.37),
  origin(2, "Chicago", "US", -87.63, 41.88),
  origin(3, "Singapura", "SG", 103.82, 1.35),
  origin(4, "Frankfurt", "DE", 8.68, 50.11),
  origin(5, "Joanesburgo", "ZA", 28.05, -26.2),
  origin(6, "Tóquio", "JP", 139.69, 35.69),
  origin(7, "Londres", "GB", -0.13, 51.51),
  origin(8, "Cidade do México", "MX", -99.13, 19.43),
  origin(9, "Mumbai", "IN", 72.88, 19.08),
  origin(10, "Buenos Aires", "AR", -58.38, -34.6),
  origin(11, "Toronto", "CA", -79.38, 43.65),
  origin(12, "Madri", "ES", -3.7, 40.42),
];

function origin(
  index: number,
  city: string,
  country: string,
  longitude: number,
  latitude: number,
): Origin {
  return {
    network: `198.18.${index}.0/24`,
    city,
    country,
    asn: 64_495 + index,
    asOrg: `Rede Exemplo ${index}`,
    longitude,
    latitude,
  };
}
