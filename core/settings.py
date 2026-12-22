import os
import re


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
