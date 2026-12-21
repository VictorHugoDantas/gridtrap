"""Geolocalização e ASN offline, a partir das bases GeoLite2 (.mmdb) carregadas em memória.

Nenhuma consulta sai da máquina: um serviço HTTP de GeoIP vazaria os IPs observados para
terceiros, teria limite de taxa e adicionaria latência e ponto de falha ao pipeline.
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from typing import Any

import maxminddb

log = logging.getLogger(__name__)

IPAddress = IPv4Address | IPv6Address


@dataclass(frozen=True)
class Geolocation:
    country_code: str | None = None
    city: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_radius_km: int | None = None
    asn: int | None = None
    as_org: str | None = None


UNRESOLVED = Geolocation()


class GeoIPResolver:
    def __init__(
        self,
        city_db: maxminddb.Reader | None,
        asn_db: maxminddb.Reader | None,
        cache_size: int = 65_536,
    ) -> None:
        self._city_db = city_db
        self._asn_db = asn_db
        # Scanners repetem o mesmo IP milhares de vezes; o cache evita refazer a busca na árvore.
        self.resolve = functools.lru_cache(maxsize=cache_size)(self._lookup)

    @classmethod
    def from_files(cls, city_path: Path | None, asn_path: Path | None) -> GeoIPResolver:
        city_db = maxminddb.open_database(city_path, maxminddb.MODE_MEMORY) if city_path else None
        asn_db = maxminddb.open_database(asn_path, maxminddb.MODE_MEMORY) if asn_path else None
        if city_db is None and asn_db is None:
            log.warning("bases GeoLite2 não configuradas: eventos serão gravados sem localização")
        return cls(city_db, asn_db)

    def _lookup(self, ip: IPAddress) -> Geolocation:
        if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if not ip.is_global or (self._city_db is None and self._asn_db is None):
            return UNRESOLVED

        city = _as_dict(self._city_db.get(ip)) if self._city_db else {}
        asn = _as_dict(self._asn_db.get(ip)) if self._asn_db else {}
        location = _as_dict(city.get("location"))
        return Geolocation(
            country_code=_as_dict(city.get("country")).get("iso_code"),
            city=_as_dict(_as_dict(city.get("city")).get("names")).get("en"),
            latitude=location.get("latitude"),
            longitude=location.get("longitude"),
            accuracy_radius_km=location.get("accuracy_radius"),
            asn=asn.get("autonomous_system_number"),
            as_org=asn.get("autonomous_system_organization"),
        )

    def close(self) -> None:
        for db in (self._city_db, self._asn_db):
            if db is not None:
                db.close()


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}
