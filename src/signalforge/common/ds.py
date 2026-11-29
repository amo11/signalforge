"""The ds partition convention: every table is partitioned daily on ds = STRING 'YYYY-MM-DD'."""
from datetime import datetime
from zoneinfo import ZoneInfo

MARKET_TZ = ZoneInfo("America/New_York")


def today_ds() -> str:
    """Today's date in New York (market time) as 'YYYY-MM-DD'."""
    return datetime.now(MARKET_TZ).strftime("%Y-%m-%d")


def resolve_ds(ds: str | None) -> str:
    """Return ds if given (validated), else today's ds. Fails fast on a malformed value, since ds goes into SQL."""
    if not ds:
        return today_ds()
    datetime.strptime(ds, "%Y-%m-%d")
    return ds
