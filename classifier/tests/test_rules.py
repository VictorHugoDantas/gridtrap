from conftest import closed, event, opened, span

from gridtrap_classifier.activity import SessionAggregator
from gridtrap_classifier.assessment import LLM_INTENTS
from gridtrap_classifier.rules import allowed_intents, classify_by_rules, techniques_for


def digest(*events):
    return SessionAggregator().aggregate((span("s1", 0, 60),), list(events)).digest


def test_connection_without_requests_is_a_port_scan():
    result = classify_by_rules(digest(opened("s1", 0), closed("s1", 1, reason="read_timeout")))
    assert result.intent == "port_scan"
    assert result.techniques == ("T0846",)


def test_session_control_frames_alone_are_still_a_port_scan():
    startdt = event("s1", 1, "connection", protocol="iec104", function_name="STARTDT_ACT")
    assert classify_by_rules(digest(startdt)).intent == "port_scan"


def test_only_unparseable_bytes_is_a_non_ics_probe():
    result = classify_by_rules(digest(event("s1", 1, "malformed", raw_hex="16030100")))
    assert result.intent == "non_ics_probe"


def test_device_identification_is_identification():
    result = classify_by_rules(
        digest(
            event("s1", 1, "fingerprint", function_name="read_device_identification"),
            event("s1", 2, "read", function_name="read_holding_registers", address=0),
        )
    )
    assert result.intent == "identification"
    assert result.techniques == ("T0888",)


def test_repeated_reads_are_enumeration():
    reads = [
        event("s1", i, "read", function_name="read_holding_registers", address=0) for i in range(20)
    ]
    result = classify_by_rules(digest(*reads))
    assert result.intent == "enumeration"
    assert set(result.techniques) == {"T0861", "T0801"}


def test_writes_commands_and_invalid_functions_go_to_the_model():
    write = event("s1", 1, "write", function_name="write_single_register", address=100)
    trip = event(
        "s1", 2, "critical_command", function_name="write_single_coil", breaker_command="open"
    )
    invalid = event("s1", 3, "invalid_function", function_name="unknown")
    read = event("s1", 4, "read", function_name="read_coils", address=0)
    assert classify_by_rules(digest(write)) is None
    assert classify_by_rules(digest(trip)) is None
    assert classify_by_rules(digest(read, invalid)) is None
    assert classify_by_rules(digest(event("s1", 1, "malformed"), read)) is None


def test_fourth_distinct_read_turns_identification_into_enumeration():
    functions = (
        "read_coils",
        "read_discrete_inputs",
        "read_holding_registers",
        "read_input_registers",
    )
    reads = [
        event("s1", i, "read", function_name=name, address=0) for i, name in enumerate(functions)
    ]
    assert classify_by_rules(digest(*reads[:3])).intent == "identification"
    assert classify_by_rules(digest(*reads)).intent == "enumeration"


def test_breaker_commands_are_control_manipulation():
    trip = event(
        "s1", 1, "critical_command", function_name="write_single_coil", breaker_command="open"
    )
    assert techniques_for(digest(trip)) == ("T0831", "T0855")


def test_repeated_breaker_commands_are_brute_force_io():
    toggles = [
        event(
            "s1",
            i,
            "critical_command",
            function_name="write_single_coil",
            breaker_command="open" if i % 2 else "close",
        )
        for i in range(4)
    ]
    assert techniques_for(digest(*toggles)) == ("T0806", "T0831", "T0855")
    assert "T0806" not in techniques_for(digest(*toggles[:3]))


def test_one_trip_per_protocol_is_coordinated_not_brute_force():
    modbus = event(
        "s1", 1, "critical_command", function_name="write_single_coil", breaker_command="open"
    )
    iec104 = [
        event(
            "s1",
            2 + i,
            "critical_command",
            "iec104",
            function_name="C_DC_NA_1",
            ioa=3001,
            breaker_command="open",
        )
        for i in range(2)
    ]
    dnp3 = [
        event(
            "s1",
            4 + i,
            "critical_command",
            "dnp3",
            function_name=name,
            objects=["g12v1 q28"],
            breaker_command="open",
        )
        for i, name in enumerate(("SELECT", "OPERATE"))
    ]
    found = techniques_for(digest(modbus, *iec104, *dnp3))
    assert "T0831" in found
    assert "T0806" not in found


def test_setting_write_restart_and_flood_have_their_own_techniques():
    setting = event("s1", 1, "write", function_name="write_single_register", address=101)
    assert techniques_for(digest(setting)) == ("T0836", "T0855")

    restart = event("s1", 1, "critical_command", "dnp3", function_name="COLD_RESTART")
    assert techniques_for(digest(restart)) == ("T0816", "T0855")

    flood = event("s1", 2, "rate_limited", reason="rate_limit")
    assert "T0814" in techniques_for(digest(setting, flood))


def test_invalid_functions_are_discovery_and_the_list_is_capped():
    sweep = [
        event("s1", i, "invalid_function", function_name=f"unknown_0x{i:02x}") for i in range(3)
    ]
    assert techniques_for(digest(*sweep)) == ("T0846",)

    everything = [
        event("s1", 1, "critical_command", "dnp3", function_name="COLD_RESTART"),
        *[
            event(
                "s1",
                2 + i,
                "critical_command",
                function_name="write_single_coil",
                breaker_command="open",
            )
            for i in range(5)
        ],
        event("s1", 8, "write", function_name="write_single_register", address=101),
        event("s1", 9, "rate_limited", reason="rate_limit"),
        event("s1", 10, "fingerprint", function_name="read_device_identification"),
        *sweep,
    ]
    assert techniques_for(digest(*everything)) == (
        "T0816",
        "T0806",
        "T0831",
        "T0836",
        "T0855",
        "T0814",
    )


def test_evidence_narrows_the_intents_offered_to_the_model():
    setting = event("s1", 1, "write", function_name="write_single_register", address=101)
    trip = event(
        "s1", 2, "critical_command", function_name="write_single_coil", breaker_command="open"
    )
    restart = event("s1", 1, "critical_command", "dnp3", function_name="WARM_RESTART")
    invalid = event("s1", 1, "invalid_function", function_name="unknown_0x5a")
    read = event("s1", 2, "read", function_name="read_coils", address=0)

    assert allowed_intents(digest(setting, trip)) == ("disruption",)
    assert allowed_intents(digest(restart)) == ("disruption",)
    assert allowed_intents(digest(setting)) == ("manipulation", "tool_testing")
    assert allowed_intents(digest(invalid, read)) == LLM_INTENTS
