"""Gmail, read-only: sign-in, the search for likely hiring mail, and reading one message.

Only the `gmail.readonly` scope is ever asked for, and a token with any other scope is refused, so
nothing here can send, delete, label or change mail. Only GET requests are made.

Files (next to the database, in data/, which .gitignore keeps out of Git):
  gmail-client-secret.json  the OAuth client you download from Google Cloud (Desktop app)
  gmail-token.json          written by --connect: the refresh token (owner-only permissions)
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Protocol

import httpx
from bs4 import BeautifulSoup

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
SECRET_NAME = "gmail-client-secret.json"
TOKEN_NAME = "gmail-token.json"
ACCOUNT_KEY = "gmail_account"
"""app_settings key: the signed-in address, for "Connected as …" and the Gmail links."""

BODY_CHARS = 4000
"""How much of a message's text is sent to Claude to sort it. It's never stored."""
MAX_MESSAGES = 300
"""At most this many new messages are read per check, oldest first; the next check carries on from
the newest one read (check.py resume_from), so none are skipped."""
MAX_IDS = 5000
"""How many matching ids a search lists (ids are cheap; already-read ones are skipped)."""

ATS_DOMAINS = (
    "greenhouse.io", "greenhouse-mail.io", "lever.co", "myworkday.com", "workday.com", "ashbyhq.com",
    "workable.com", "workablemail.com", "icims.com", "smartrecruiters.com", "smartrecruiters.net",
    "jobvite.com", "taleo.net", "successfactors.com", "bamboohr.com", "jazzhr.com", "applytojob.com",
    "rippling.com", "recruitee.com", "teamtailor.com", "breezy.hr", "paylocity.com", "ultipro.com",
    "ukg.com", "adp.com", "dayforcehcm.com", "oraclecloud.com", "pinpointhq.com", "gem.com", "dover.com",
)  # fmt: skip
SUBJECT_WORDS = (
    "application", "applying", "applied", "interview", "interviewing", "offer", '"next steps"',
    "candidacy", "candidate", '"phone screen"', "assessment", "recruiter",
)  # fmt: skip


class GmailError(Exception):
    """Gmail couldn't be read. The message is the reason in plain words, for Settings."""


def secret_path(data_dir: Path) -> Path:
    return data_dir / SECRET_NAME


def token_path(data_dir: Path) -> Path:
    return data_dir / TOKEN_NAME


def query(after: datetime) -> str:
    """The search: mail since `after` from an ATS, or with a hiring word in the subject. Subject
    matches leave out Promotions (marketing "offers"); ATS mail is read wherever it landed."""
    senders = " OR ".join(ATS_DOMAINS)
    words = " OR ".join(SUBJECT_WORDS)
    return f"after:{int(after.timestamp())} -in:sent -in:chats -in:drafts (from:({senders}) OR (subject:({words}) -category:promotions))"


# ---------------- Sign-in ----------------


def connect(data_dir: Path) -> str:
    """Run Google's sign-in in the browser and save the token. Returns the signed-in address."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = secret_path(data_dir)
    if not secret.is_file():
        raise GmailError(f"no OAuth client file at {secret}: download it from Google Cloud first (see README, Email watcher)")
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(secret), scopes=[SCOPE])
    except (ValueError, OSError, json.JSONDecodeError):
        raise GmailError(f"{secret} isn't an OAuth client file: download the Desktop app client's JSON again") from None
    try:
        creds = flow.run_local_server(port=0, open_browser=True, prompt="consent")
    except Warning:  # oauthlib: "Scope has changed" (the permission was unticked)
        raise GmailError("Google didn't grant read-only Gmail access (was the permission unticked?); nothing was saved") from None
    except Exception as exc:  # a closed browser, a refused consent, no network
        raise GmailError(f"sign-in didn't finish ({type(exc).__name__}: {str(exc)[:200]}); nothing was saved") from None
    _check_scopes(creds.granted_scopes if getattr(creds, "granted_scopes", None) else creds.scopes)
    _write_token(token_path(data_dir), creds.to_json())
    return profile_address(creds.token)


def _check_scopes(scopes: Any) -> None:
    granted = set(scopes or [])
    if granted != {SCOPE}:
        raise GmailError("the Gmail sign-in isn't read-only: run uv run python -m inbox --connect again")


def _write_token(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o600)  # an older file keeps its permissions on O_CREAT


def connected(data_dir: Path) -> bool:
    return token_path(data_dir).is_file()


def access_token(data_dir: Path) -> str:
    """A fresh access token from the saved one (refreshed and saved again when it has expired)."""
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = token_path(data_dir)
    if not path.is_file():
        raise GmailError("Gmail isn't connected: run uv run python -m inbox --connect")
    try:
        # The scopes the file itself records: passing scopes= here would fill them in and always match.
        _check_scopes(json.loads(path.read_text(encoding="utf-8")).get("scopes"))
        creds = Credentials.from_authorized_user_file(str(path))
    except (ValueError, OSError, json.JSONDecodeError, AttributeError):
        raise GmailError("the saved Gmail sign-in can't be read: run uv run python -m inbox --connect again") from None
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError:
            raise GmailError("Gmail's sign-in expired or was revoked: run uv run python -m inbox --connect again") from None
        except TransportError:
            raise GmailError("Gmail couldn't be reached (no internet?)") from None
        _write_token(path, creds.to_json())
    return creds.token


def profile_address(token: str) -> str:
    with httpx.Client(timeout=30) as client:
        return str(_get(client, token, f"{API}/profile").get("emailAddress") or "")


# ---------------- Reading ----------------


@dataclass(frozen=True)
class Message:
    id: str
    thread_id: str | None
    received_at: str  # UTC ISO
    sender: str  # "Acme Recruiting <no-reply@acme.com>"
    sender_address: str
    subject: str
    body: str  # plain text, cut to BODY_CHARS; never stored


class Mailbox(Protocol):
    def search(self, q: str) -> list[str]: ...
    def message(self, gmail_id: str) -> Message: ...


class Gmail:
    """The real mailbox, over the REST API with httpx. GET only."""

    def __init__(self, token: str, client: httpx.Client | None = None):
        self.token = token
        self.client = client or httpx.Client(timeout=30)

    def search(self, q: str) -> list[str]:
        """Every message id matching `q` (up to MAX_IDS), newest first, as Gmail lists them."""
        ids: list[str] = []
        page: str | None = None
        while len(ids) < MAX_IDS:
            params = {"q": q, "maxResults": "500", **({"pageToken": page} if page else {})}
            data = _get(self.client, self.token, f"{API}/messages", params)
            ids += [m["id"] for m in data.get("messages") or [] if isinstance(m, dict) and m.get("id")]
            page = data.get("nextPageToken")
            if not page:
                break
        return ids[:MAX_IDS]

    def message(self, gmail_id: str) -> Message:
        return parse_message(_get(self.client, self.token, f"{API}/messages/{gmail_id}", {"format": "full"}))


def _get(client: httpx.Client, token: str, url: str, params: dict | None = None) -> dict:
    try:
        r = client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        raise GmailError("Gmail couldn't be reached (no internet?)") from None
    if r.status_code == 401:
        raise GmailError("Gmail's sign-in expired or was revoked: run uv run python -m inbox --connect again")
    if r.status_code == 403:
        raise GmailError("Gmail refused access (is the Gmail API turned on for your Google Cloud project?)")
    if r.status_code == 429:
        raise GmailError("Gmail asked us to slow down (too many requests)")
    if r.status_code >= 400:
        raise GmailError(f"Gmail answered with an error ({r.status_code})")
    try:
        data = r.json()
    except ValueError:
        raise GmailError("Gmail's answer couldn't be read") from None
    return data if isinstance(data, dict) else {}


def parse_message(data: dict) -> Message:
    payload = data.get("payload") or {}
    headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers") or [] if isinstance(h, dict)}
    try:
        received = datetime.fromtimestamp(int(data.get("internalDate")) / 1000, UTC)
    except (TypeError, ValueError):
        received = datetime.now(UTC)
    sender = headers.get("from", "").strip()
    return Message(
        id=str(data.get("id")),
        thread_id=data.get("threadId"),
        received_at=received.isoformat(timespec="seconds"),
        sender=sender[:200],
        sender_address=parseaddr(sender)[1].lower(),
        subject=headers.get("subject", "").strip()[:300],
        body=(body_text(payload) or str(data.get("snippet") or ""))[:BODY_CHARS],
    )


def _parts(part: dict) -> Iterator[dict]:
    yield part
    for p in part.get("parts") or []:
        if isinstance(p, dict):
            yield from _parts(p)


def _decode(data: str | None) -> str:
    if not data:
        return ""
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def body_text(payload: dict) -> str:
    """The message's text: its text/plain part, else its HTML as text. Whitespace squeezed."""
    plain = html = ""
    for p in _parts(payload):
        mime = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if mime == "text/plain" and not plain:
            plain = _decode(data)
        elif mime == "text/html" and not html:
            html = _decode(data)
    text = plain or (BeautifulSoup(html, "html.parser").get_text(" ") if html else "")
    return " ".join(text.split())

