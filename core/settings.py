import os
import re
from urllib.parse import urlsplit

LOCAL_DASHBOARD_HOSTS = ("127.0.0.1", "localhost", "testserver")


def schedule_enabled():
    value = os.getenv("VMS_SCHEDULE", "true").lower()
    if value not in {"true", "false"}:
        raise ValueError("VMS_SCHEDULE must be true or false")
    return value == "true"


def snapshot_days():
    value = os.getenv("VMS_SNAPSHOT_DAYS", "365")
    if not re.fullmatch(r"[0-9]{1,5}", value):
        raise ValueError("VMS_SNAPSHOT_DAYS must be an integer from 0 to 99999")
    return int(value)


def validate_clock(value):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("VMS_TIME / --time must be HH:MM in 24-hour format")


def dashboard_origin():
    value = os.getenv("VMS_PUBLIC_ORIGIN", "")
    if not value:
        return None

    message = "VMS_PUBLIC_ORIGIN must be a canonical HTTPS origin (no path or trailing slash)"
    try:
        origin = urlsplit(value)
        port = origin.port
    except ValueError as exc:
        raise ValueError(message) from exc

    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    host = origin.hostname or ""
    authority = host if port in (None, 443) else f"{host}:{port}"
    if (
        not re.fullmatch(rf"{label}(?:\.{label})*", host)
        or host in LOCAL_DASHBOARD_HOSTS
        or port == 0
        or value != f"https://{authority}"
    ):
        raise ValueError(message)
    return origin
