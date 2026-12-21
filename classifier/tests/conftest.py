from datetime import UTC, datetime, timedelta

from gridtrap_classifier.activity import ObservedEvent, SessionSpan

BASE = datetime(2030, 3, 4, 10, tzinfo=UTC)


def span(session_id, offset_s, length_s=5, ip="203.0.113.7", requests=1, severity="low"):
    started = BASE + timedelta(seconds=offset_s)
    return SessionSpan(
        session_id=session_id,
        src_ip=ip,
        started=started,
        ended=started + timedelta(seconds=length_s),
        requests=requests,
        max_severity=severity,
    )


def event(session_id, offset_s, category, protocol="modbus", event_type="request", **details):
    return ObservedEvent(
        session_id=session_id,
        observed_at=BASE + timedelta(seconds=offset_s),
        protocol=protocol,
        event_type=event_type,
        category=category,
        details=details,
    )


def opened(session_id, offset_s, protocol="modbus"):
    return event(session_id, offset_s, "connection", protocol, "connection_open")


def closed(session_id, offset_s, reason="client_closed", protocol="modbus"):
    return event(session_id, offset_s, "connection", protocol, "connection_close", reason=reason)
