from datetime import datetime, timezone


def utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return utc_naive(value).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
