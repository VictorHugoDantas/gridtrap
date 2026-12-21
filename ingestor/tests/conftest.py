import json
from datetime import UTC, datetime

import pytest
from mmdb_writer import MMDBWriter
from netaddr import IPSet

from gridtrap_ingestor.geoip import GeoIPResolver

SAO_PAULO_NET = "81.10.0.0/16"
SAO_PAULO_IP = "81.10.20.30"
SAO_PAULO_LAT, SAO_PAULO_LON = -23.5475, -46.6361
ASN_ONLY_NET = "45.200.0.0/16"
ASN_ONLY_IP = "45.200.1.1"


def sensor_event(**overrides) -> dict:
    event = {
        "schema_version": 1,
        "ts": datetime(2026, 12, 8, 18, 45, tzinfo=UTC).isoformat(),
        "sensor_id": "sensor-local",
        "protocol": "modbus",
        "session_id": "eaa2b9126ee743c6",
        "event_type": "request",
        "category": "critical_command",
        "severity": "critical",
        "src_ip": SAO_PAULO_IP,
        "src_port": 51967,
        "details": {"function_code": 5, "address": 0, "values": [0], "breaker_command": "open"},
    }
    event.update(overrides)
    return event


def sensor_event_json(**overrides) -> str:
    return json.dumps(sensor_event(**overrides))


@pytest.fixture(scope="session")
def geoip_dbs(tmp_path_factory):
    directory = tmp_path_factory.mktemp("geoip")
    city = MMDBWriter(ip_version=6, ipv4_compatible=True, database_type="GeoLite2-City")
    city.insert_network(
        IPSet([SAO_PAULO_NET]),
        {
            "country": {"iso_code": "BR"},
            "city": {"names": {"en": "São Paulo"}},
            "location": {
                "latitude": SAO_PAULO_LAT,
                "longitude": SAO_PAULO_LON,
                "accuracy_radius": 20,
            },
        },
    )
    city_path = directory / "GeoLite2-City.mmdb"
    city.to_db_file(str(city_path))

    asn = MMDBWriter(ip_version=6, ipv4_compatible=True, database_type="GeoLite2-ASN")
    asn.insert_network(
        IPSet([SAO_PAULO_NET]),
        {"autonomous_system_number": 64500, "autonomous_system_organization": "Exemplo Telecom"},
    )
    asn.insert_network(
        IPSet([ASN_ONLY_NET]),
        {"autonomous_system_number": 64501, "autonomous_system_organization": "Hosting Ltda"},
    )
    asn_path = directory / "GeoLite2-ASN.mmdb"
    asn.to_db_file(str(asn_path))
    return city_path, asn_path


@pytest.fixture
def resolver(geoip_dbs):
    resolver = GeoIPResolver.from_files(*geoip_dbs)
    yield resolver
    resolver.close()
