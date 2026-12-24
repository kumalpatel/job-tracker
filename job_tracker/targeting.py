"""What Settings says to look for, and which sources to check (SPEC.md "Who it's for / targeting").

The dashboard writes two JSON values to `app_settings`:

- `filters`: {"max_required_years": null | int, "places": {"phoenix_metro": bool, "tucson": bool,
  "prescott": bool, "casa_grande_maricopa": bool}, "remote": bool, "worth_moving": bool}
- `sources`: {"greenhouse": bool, "lever": bool, "ashby": bool, "workable": bool, "workday": bool,
  "indeed": bool}

A missing key, or a value that isn't what it should be, means the default, which is exactly what
the run did before Settings could change it: no limit on years asked (they only lower the score),
every place, remote in the US, the Worth moving for list on, every source. A place missing from a saved value is on, so a place
added later starts on. A value that can't be read is logged once and the default used, so a bad
write never stops a run.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field

from .models import ATS_NAMES

log = logging.getLogger(__name__)

PLACE_KEYS: tuple[str, ...] = ("phoenix_metro", "tucson", "prescott", "casa_grande_maricopa")
PLACE_LABELS: dict[str, str] = {
    "phoenix_metro": "Phoenix Metro",
    "tucson": "Tucson",
    "prescott": "Prescott",
    "casa_grande_maricopa": "Casa Grande & Maricopa",
}
SOURCE_KEYS: tuple[str, ...] = (*ATS_NAMES, "indeed")
MAX_YEARS = 30
"""The highest limit that makes sense; anything above it is treated as no limit."""

FILTERS_KEY = "filters"
SOURCES_KEY = "sources"
APPLIED_KEY = "filters_applied"
"""The `filters` text (as a JSON string; "" for none) the stored filter results were worked out
with. Written by every re-filter; the dashboard re-scores while it differs from `filters`."""


@dataclass(frozen=True)
class Targeting:
    max_required_years: int | None = None
    """Drop a job that *requires* more years than this (preferred years never count). None: no limit."""
    places: frozenset[str] = field(default_factory=lambda: frozenset(PLACE_KEYS))
    remote: bool = True
    worth_moving: bool = True
    """Keep a job that fails only on location because it's somewhere else in the US, as "Worth
    moving for" (filters.move_for), instead of excluding it."""

    @property
    def phoenix_metro(self) -> bool:
        return "phoenix_metro" in self.places

    @property
    def phoenix_search(self) -> bool:
        """Indeed's Phoenix search (50 miles) is wanted: it covers the Phoenix metro and also reaches
        Casa Grande and Maricopa, which have no search of their own."""
        return bool(self.places & {"phoenix_metro", "casa_grande_maricopa"})


DEFAULT = Targeting()


def raw(conn: sqlite3.Connection, key: str) -> str | None:
    """The stored text of a setting, or None if there's none (or no app_settings table yet)."""
    try:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return None  # an old database without app_settings: defaults
    return None if row is None else row[0]


def decode(text: str | None, key: str) -> object:
    """A setting's JSON, or None (the defaults) if it's missing or unreadable."""
    if text is None:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        log.warning("Settings: %s isn't readable JSON; using the defaults", key)
        return None


def _setting(conn: sqlite3.Connection, key: str) -> object:
    return decode(raw(conn, key), key)


def _bool(value: object, default: bool, what: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    log.warning("Settings: %s isn't on or off (%r); using %s", what, value, "on" if default else "off")
    return default


def parse_filters(raw: object) -> Targeting:
    """The `filters` setting, with the default for anything missing or wrong."""
    if raw is None:
        return DEFAULT
    if not isinstance(raw, dict):
        log.warning("Settings: filters isn't an object (%r); using the defaults", raw)
        return DEFAULT
    years = raw.get("max_required_years")
    if isinstance(years, float) and years.is_integer():
        years = int(years)  # 3.0 is 3, as the dashboard reads it
    if years is not None and not (isinstance(years, int) and not isinstance(years, bool) and 0 <= years <= MAX_YEARS):
        log.warning("Settings: max_required_years %r isn't a whole number of years; using no limit", years)
        years = None
    places_raw = raw.get("places")
    if places_raw is not None and not isinstance(places_raw, dict):
        log.warning("Settings: places isn't an object (%r); using all places", places_raw)
        places_raw = None
    places = frozenset(k for k in PLACE_KEYS if _bool((places_raw or {}).get(k), True, f"place {k}"))
    return Targeting(
        max_required_years=years,
        places=places,
        remote=_bool(raw.get("remote"), True, "remote"),
        worth_moving=_bool(raw.get("worth_moving"), True, "worth_moving"),
    )


def parse_sources(raw: object) -> tuple[str, ...]:
    """The sources that are on, in the usual order. All of them by default. If the setting turns
    every one off (the dashboard refuses that, but a hand edit could), all are checked."""
    if raw is None:
        return SOURCE_KEYS
    if not isinstance(raw, dict):
        log.warning("Settings: sources isn't an object (%r); checking every source", raw)
        return SOURCE_KEYS
    on = tuple(s for s in SOURCE_KEYS if _bool(raw.get(s), True, f"source {s}"))
    if not on:
        log.warning("Settings: every source is off; checking every source")
        return SOURCE_KEYS
    return on


def load(conn: sqlite3.Connection) -> Targeting:
    return parse_filters(_setting(conn, FILTERS_KEY))


def enabled_sources(conn: sqlite3.Connection) -> tuple[str, ...]:
    return parse_sources(_setting(conn, SOURCES_KEY))
