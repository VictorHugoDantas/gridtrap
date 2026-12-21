from ipaddress import ip_address

from conftest import (
    ASN_ONLY_IP,
    SAO_PAULO_IP,
    SAO_PAULO_LAT,
    SAO_PAULO_LON,
    sensor_event_json,
)

from gridtrap_ingestor.contract import parse_event
from gridtrap_ingestor.geoip import UNRESOLVED, GeoIPResolver
from gridtrap_ingestor.store import EventRecord


def test_resolves_city_and_asn(resolver):
    geo = resolver.resolve(ip_address(SAO_PAULO_IP))
    assert geo.country_code == "BR"
    assert geo.city == "São Paulo"
    assert (geo.latitude, geo.longitude) == (SAO_PAULO_LAT, SAO_PAULO_LON)
    assert geo.accuracy_radius_km == 20
    assert (geo.asn, geo.as_org) == (64500, "Exemplo Telecom")


def test_asn_without_city(resolver):
    geo = resolver.resolve(ip_address(ASN_ONLY_IP))
    assert geo.asn == 64501
    assert geo.latitude is None and geo.country_code is None


def test_ipv4_mapped_ipv6_is_normalized(resolver):
    geo = resolver.resolve(ip_address(f"::ffff:{SAO_PAULO_IP}"))
    assert geo.country_code == "BR"


def test_non_global_addresses_are_not_looked_up(resolver):
    for ip in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "203.0.113.45", "fe80::1"):
        assert resolver.resolve(ip_address(ip)) is UNRESOLVED


def test_unknown_global_address(resolver):
    assert resolver.resolve(ip_address("8.8.8.8")) == UNRESOLVED


def test_repeated_lookups_hit_the_cache(resolver):
    for _ in range(100):
        resolver.resolve(ip_address(SAO_PAULO_IP))
    assert resolver.resolve.cache_info().hits >= 99


def test_without_databases_every_lookup_is_unresolved():
    resolver = GeoIPResolver.from_files(None, None)
    assert resolver.resolve(ip_address(SAO_PAULO_IP)) is UNRESOLVED


def test_record_passes_longitude_before_latitude(resolver):
    event = parse_event(sensor_event_json())
    params = EventRecord("1-0", event, resolver.resolve(event.src_ip)).as_params()
    assert (params[15], params[16]) == (SAO_PAULO_LON, SAO_PAULO_LAT)
