from gridtrap_sensor.config import SensorConfig


def test_ports_come_from_environment(monkeypatch):
    monkeypatch.setenv("GRIDTRAP_MODBUS_PORT", "1502")
    monkeypatch.setenv("GRIDTRAP_IEC104_PORT", "")
    monkeypatch.delenv("GRIDTRAP_DNP3_PORT", raising=False)
    monkeypatch.setenv("GRIDTRAP_DNP3_ADDRESS", "4")
    config = SensorConfig.from_env()
    assert config.modbus_port == 1502
    assert config.iec104_port is None
    assert config.dnp3_port == 20000
    assert config.dnp3_address == 4
