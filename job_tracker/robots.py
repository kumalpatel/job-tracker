"""What a robots.txt allows, read the standard way (RFC 9309). fetch.py decides what a missing or
broken file means; this only reads the rules of one that answered.

Python's own `urllib.robotparser` takes the first rule that matches and treats `*` and `$` as plain
characters, so it reads "Disallow: /" followed by "Allow: /careers" as a closed site, and misses
"Disallow: */apply" altogether. Here:
- The most specific (longest) matching rule wins, wherever it is in the file. Allow wins a tie.
- `*` stands for any characters, and `$` at the end of a rule for the end of the address.
- The rules for our own agent replace the ones for `*`. Groups that name the same agent add up.
- An address no rule matches is allowed, and so is robots.txt itself.
- "%7Efoo" and "~foo", or "%c3%a9" and "é", are the same address.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import httpx

_AGENT = re.compile(r"[A-Za-z_-]+")
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_ESCAPE = frozenset("*$\"<>[\\]^`{|}")
"""`*` and `$`, plus what isn't legal in a path or query (httpx escapes most of these before sending)."""
_ESCAPED = re.compile(r"%([0-9A-Fa-f]{2})")


@dataclass(frozen=True)
class _Rule:
    allow: bool
    parts: tuple[str, ...]
    """What's between the `*`s."""
    to_end: bool
    """It ended in `$`."""
    length: int

    def matches(self, target: str) -> bool:
        first, *rest = self.parts
        if not target.startswith(first):
            return False
        if not rest:
            return not self.to_end or target == first
        at = len(first)
        *middle, last = rest
        for part in middle:
            found = target.find(part, at)
            if found < 0:
                return False
            at = found + len(part)
        if self.to_end:
            return len(target) - len(last) >= at and target.endswith(last)
        return target.find(last, at) >= 0


@dataclass
class _Group:
    blocks: list[list[_Rule]] = field(default_factory=list)
    """The rules under each run of User-agent lines that names it. Agents named together share one
    list, so a file with thousands of names stays quick to read."""
    delay: float | None = None


class RobotsRules:
    """The rules of one robots.txt."""

    def __init__(self, text: str):
        self._groups: dict[str, _Group] = {}
        current: dict[str, _Group] = {}
        rules: list[_Rule] = []
        naming = False  # still in the run of User-agent lines that starts a group
        for raw in text.removeprefix("\ufeff").splitlines():
            key, colon, value = raw.partition("#")[0].partition(":")
            if not colon:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if not naming:
                    current, rules, naming = {}, [], True
                if (agent := _agent(value)) is not None and agent not in current:
                    current[agent] = self._groups.setdefault(agent, _Group())
                    current[agent].blocks.append(rules)
            elif key in ("allow", "disallow"):
                naming = False
                if value:  # an empty rule matches nothing
                    rules.append(_rule(key == "allow", value))
            elif key == "crawl-delay":
                if (delay := _seconds(value)) is not None:
                    for group in current.values():
                        group.delay = max(group.delay or 0.0, delay)
            # Only Allow and Disallow end a run of User-agent lines: the standard says other lines
            # (Crawl-delay, Sitemap, Host) mustn't change how those are read.

    def allows(self, agent: str, url: str) -> bool:
        target = _canonical(httpx.URL(url).raw_path.decode("ascii"))  # as it will be sent
        if target.partition("?")[0] == "/robots.txt":
            return True
        matching = [r for block in self._for(agent).blocks for r in block if r.matches(target)]
        return not matching or max(matching, key=lambda r: (r.length, r.allow)).allow

    def crawl_delay(self, agent: str) -> float | None:
        return self._for(agent).delay

    def _for(self, agent: str) -> _Group:
        return self._groups.get(agent.lower()) or self._groups.get("*") or _Group()


def _agent(value: str) -> str | None:
    """The name a User-agent line gives, without a version ("Job-Tracker/1.0" → "job-tracker")."""
    if value.startswith("*"):
        return "*"
    m = _AGENT.match(value)
    return m[0].lower() if m else None


def _seconds(value: str) -> float | None:
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _rule(allow: bool, path: str) -> _Rule:
    to_end = path.endswith("$")
    parts = tuple(_canonical(p) for p in path.removesuffix("$").split("*"))
    return _Rule(allow, parts, to_end, length=sum(map(len, parts)) + len(parts) - 1 + to_end)


def _canonical(text: str) -> str:
    """One spelling per address: characters that never need escaping are plain, the rest that were
    escaped (or aren't legal there) are %XX. `*` and `$` are escaped, so in an address
    they're only ever themselves."""
    out: list[str] = []
    at = 0
    while at < len(text):
        if m := _ESCAPED.match(text, at):
            char = chr(int(m[1], 16))
            out.append(char if char in _UNRESERVED else m[0].upper())
            at = m.end()
            continue
        char = text[at]
        plain = "!" <= char <= "~" and char not in _ESCAPE
        out.append(char if plain else "".join(f"%{b:02X}" for b in char.encode("utf-8", "replace")))
        at += 1
    return "".join(out)
