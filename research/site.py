"""Which site is the company's own, and which addresses may be asked.

Only a site its posting or apply link names, and only when the name fits the company's ("Tamarind Technology,
LLC" and tamarindtechnology.com): a posting also names tools, partners and job boards. An email address
counts as naming its site (jobs@veeva.com). Anything less certain is left for Kumal to give on the job page.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

from job_tracker.dedupe import company_key

NEVER = ("linkedin.com", "lnkd.in", "licdn.com")
"""Never opened, whoever names it and wherever a redirect goes (SPEC.md)."""
NOT_THEIRS = (
    "greenhouse.io", "grnh.se", "lever.co", "ashbyhq.com", "workable.com", "myworkdayjobs.com", "workday.com",
    "icims.com", "smartrecruiters.com", "jobvite.com", "taleo.net", "bamboohr.com", "indeed.com", "glassdoor.com",
    "ziprecruiter.com", "dice.com", "monster.com", "wellfound.com", "builtin.com",
    "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com",
    "bit.ly", "t.co", "tinyurl.com",
)  # fmt: skip
"""Job boards, social sites and link shorteners. web/lib/drafting-shared.ts has the same two lists; a test keeps them equal."""
_SHARED_HOSTS = (
    "github.io", "gitlab.io", "notion.site", "wixsite.com", "webflow.io", "vercel.app", "netlify.app", "web.app",
    "pages.dev", "wordpress.com", "blogspot.com", "substack.com", "carrd.co", "framer.website", "google.com",
)  # fmt: skip
"""Hosts many companies share: there, a company's site is its own host, not the whole domain."""
_TWO_PART_ENDINGS = frozenset(f"{a}.{b}" for a in ("co", "com", "org", "net", "ac", "gov") for b in ("uk", "au", "nz", "jp", "in", "br", "za", "il", "kr", "mx", "sg"))
_FILLER = frozenset(
    "inc llc hq app apps ai labs lab tech technology technologies software systems solutions health group corp co company "
    "usa us global careers jobs get try join online digital services international".split()
)
_HOST = re.compile(r"(?<![\w.-])(?:https?://)?((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24})(?![\w-])", re.IGNORECASE)


def _under(host: str, domains: Iterable[str]) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in domains)


def site_of(host: str) -> str:
    """The site a host belongs to: "careers.acme.com" → "acme.com"."""
    host = host.lower().rstrip(".")
    if _under(host, _SHARED_HOSTS):
        return host
    parts = host.split(".")
    return ".".join(parts[-3:] if ".".join(parts[-2:]) in _TWO_PART_ENDINGS else parts[-2:])


def _fits(site: str, company: str) -> bool:
    """Whether a site's name is the company's, give or take words like "labs" or "HQ"."""
    label = site.split(".")[0].replace("-", "")
    words = company_key(company).split()
    names = {"".join(words)}
    while len(words) > 1 and words[-1] in _FILLER:
        words = words[:-1]
        names.add("".join(words))
    if len(words) > 2:
        names.add("".join(words[:2]))  # "Milo's Travel Management" → milostravel.com
    names = {n for n in names if len(n) >= 3}
    bare = {label} | {label.removesuffix(f) for f in _FILLER} | {label.removeprefix(f) for f in ("get", "try", "join")}
    return bool(names & bare)


def named_site(company: str, description: str, links: Iterable[str | None] = ()) -> str | None:
    """The company's own site as its posting or apply link names it ("veeva.com"), else None."""
    hosts = [urlsplit(u).hostname or "" for u in links if u and u.startswith(("http://", "https://"))]
    # An address's "@" would hide its host from the pattern.
    hosts += [m[1] for m in _HOST.finditer(description.replace("@", " "))]
    for host in hosts:
        host = host.lower()
        if host and not _under(host, (*NEVER, *NOT_THEIRS)) and _fits(site_of(host), company):
            return site_of(host)
    return None


def clean_link(link: str) -> str | None:
    """A link that may be read as a company's site, as https, else None."""
    try:
        parts = urlsplit(link.strip())
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or port not in (None, 80, 443) or "@" in parts.netloc:
        return None
    if not _HOST.fullmatch(host) or host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa")):
        return None
    if _under(host, (*NEVER, *NOT_THEIRS)):
        return None
    return f"https://{host}{parts.path or '/'}"


def on_site(url: str, site: str) -> bool:
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return False
    return parts.scheme == "https" and port in (None, 443) and "@" not in parts.netloc and _under(host, (site,)) and not _under(host, NEVER)


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _global(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if address in _NAT64:  # an IPv4 address in an IPv6 one
        address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address.is_global and not address.is_multicast


def is_public(host: str) -> bool:
    """Every address the name points at is out on the internet, never this computer or the home network."""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
        return bool(found) and all(_global(ipaddress.ip_address(a.partition("%")[0])) for a in found)
    except (OSError, ValueError):
        return False


def may_ask(site: str, public: Callable[[str], bool] = is_public) -> Callable[[str], bool]:
    """For the fetcher: only https pages on this site, redirects and robots.txt included."""
    known: dict[str, bool] = {}

    def allowed(url: str) -> bool:
        if not on_site(url, site):
            return False
        host = (urlsplit(url).hostname or "").lower()
        if host not in known:
            known[host] = public(host)
        return known[host]

    return allowed
