from __future__ import annotations

from datetime import date, datetime


def day(d: date | datetime | None) -> str:
    """'Dec 3' on every OS (strftime's %-d is not portable to Windows)."""
    if d is None:
        return "—"
    return f"{d:%b} {d.day}"


def long_day(d: date) -> str:
    return f"{d:%A} {d:%b} {d.day}, {d.year}"
