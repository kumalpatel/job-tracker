"""A pasted link or a company's site never leads this Mac to itself or to the home network, whatever its name
points at by the time of the connection. Real sockets on this Mac, a pretend name lookup, no internet."""

import ipaddress
import socket
import threading

import httpcore
import httpx
import pytest

from job_tracker import add_company, posting, public_net
from job_tracker.posting import CantRead, read_page
from research import pages
from tailor import jobinput
from tailor.claude import TailorError

PUBLIC, HOME, SELF = "93.184.216.34", "192.168.1.20", "127.0.0.1"
REAL_SEND = httpx.HTTPTransport.handle_request


@pytest.fixture
def names(monkeypatch):
    """Names look up as given: a list is one answer per lookup, the last one repeated. Returns every address a
    connection was tried to; only those on this Mac are really made."""
    real_lookup, real_connect = socket.getaddrinfo, socket.create_connection
    table: dict[str, list[list[str]]] = {}
    tried: list[str] = []

    def lookup(host, port, *args, **kwargs):
        if host not in table:
            return real_lookup(host, port, *args, **kwargs) if _is_ip(host) else (_ for _ in ()).throw(socket.gaierror(8, "unknown"))
        answers = table[host]
        now = answers.pop(0) if len(answers) > 1 else answers[0]
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in now]

    def connect(address, *args, **kwargs):
        tried.append(address[0])
        if address[0] != SELF:
            raise ConnectionRefusedError("nothing real is asked in a test")
        return real_connect(address, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setattr(public_net, "_our_address", lambda to: None)
    # conftest stops every real client; these tests need one to get as far as the connection, which is ours above.
    monkeypatch.setattr(public_net.PublicTransport, "handle_request", REAL_SEND)
    return table, tried


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


@pytest.fixture
def device():
    """Something listening on this Mac. Returns its port and how many times it was reached."""
    server = socket.create_server((SELF, 0))
    reached: list[int] = []

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            reached.append(1)
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 2\r\nConnection: close\r\n\r\nhi")
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1], reached
    server.close()


@pytest.mark.parametrize("answers", [[[SELF]], [[HOME]], [["::1"]], [[PUBLIC, HOME]], [["::ffff:127.0.0.1"]], [["fd00::5"]], [["169.254.169.254"]], [["100.64.0.1"]], [["0.0.0.0"]]])
def test_a_name_that_points_here_is_never_connected_to(names, device, answers):
    table, tried = names
    port, reached = device
    table["evil.example"] = answers
    with httpx.Client(transport=public_net.PublicTransport()) as client, pytest.raises(httpx.ConnectError, match="home network"):
        client.get(f"http://evil.example:{port}/")
    assert (tried, reached) == ([], [])


def test_a_bare_address_is_checked_too(names, device):
    port, reached = device
    with httpx.Client(transport=public_net.PublicTransport()) as client, pytest.raises(httpx.ConnectError):
        client.get(f"http://127.0.0.1:{port}/")
    assert reached == []


def test_the_connection_goes_to_the_address_that_was_checked(names):
    """Not to the name, which would be looked up again and could have changed."""
    table, tried = names
    table["acme.example"] = [[PUBLIC], [SELF]]
    with httpx.Client(transport=public_net.PublicTransport()) as client, pytest.raises(httpx.ConnectError):
        client.get("https://acme.example/")
    assert tried == [PUBLIC]


def test_the_device_is_reachable_without_the_protection(names, device, monkeypatch):
    """So the tests above would notice if it stopped working."""
    table, _ = names
    port, reached = device
    table["evil.example"] = [[SELF]]
    monkeypatch.setattr(public_net, "may_connect", lambda address: True)
    with httpx.Client(transport=public_net.PublicTransport()) as client:
        assert client.get(f"http://evil.example:{port}/").text == "hi"
    assert reached == [1]


def test_a_pasted_link_whose_address_changes_after_the_check(names):
    table, tried = names
    table["evil.example"] = [[PUBLIC], [PUBLIC], [SELF]]  # both checks see the internet, the connection would see this Mac
    with pytest.raises(CantRead) as caught:
        read_page("https://evil.example/job/1")
    assert caught.value.why == "no_answer" and tried == []


def test_company_research_whose_address_changes_after_the_check(names):
    table, tried = names
    table["acme.com"] = table["www.acme.com"] = [[PUBLIC], [HOME]]
    with pages.fetcher_for("acme.com", sleep=lambda s: None) as f:
        assert pages.read_site(["https://acme.com/"], "acme.com", f).state == "failed"
    assert tried == []


def test_a_redirect_home_is_refused_at_the_connection(names, device, monkeypatch):
    """Even if every address may be asked for: the redirect is a new connection with its own check."""
    table, tried = names
    port, reached = device
    table["first.example"], table["router.example"] = [[SELF]], [[HOME]]
    first = ipaddress.ip_address(SELF)
    monkeypatch.setattr(public_net, "may_connect", lambda a: a == first)
    with httpx.Client(transport=public_net.PublicTransport(), follow_redirects=True) as client:
        client.event_hooks = {"response": [lambda r: _redirect(r, f"http://router.example:{port}/admin")]}
        with pytest.raises(httpx.ConnectError, match="home network"):
            client.get(f"http://first.example:{port}/")
    assert tried == [SELF] and reached == [1]


def _redirect(response: httpx.Response, to: str) -> None:
    if response.request.url.host == "first.example":
        response.status_code = 302
        response.headers["Location"] = to


def test_every_way_in_for_a_link_is_protected(names):
    """Add a job (pages and job systems), the link checker, company research, and tailoring from a link."""
    table, tried = names
    table["boards-api.greenhouse.io"] = table["evil.example"] = [[HOME]]
    for make in (posting.one_try_fetcher, add_company.one_try_fetcher):
        with make() as fetcher, pytest.raises(Exception, match="couldn't be read|network error"):
            fetcher.get_json("https://boards-api.greenhouse.io/v1/boards/acme/jobs/1")
    with pages.page_client() as client, pytest.raises(httpx.ConnectError):
        client.get("https://evil.example/")
    monkey = pytest.MonkeyPatch()
    with monkey.context() as m, pytest.raises(TailorError):
        m.setattr("job_tracker.fetch.time.sleep", lambda s: None)
        jobinput._fetch_text("http://evil.example/job")
    assert tried == []


def test_tailoring_from_a_link_keeps_no_cookies_and_asks_only_https(monkeypatch):
    seen = []

    def answer(request):
        seen.append((str(request.url), request.headers.get("cookie")))
        to = {"/job": "http://b.example/next", "/next": "https://b.example:8080/admin"}.get(request.url.path)
        return httpx.Response(302 if to else 404, headers={"Set-Cookie": "sid=1", **({"Location": to} if to else {})})

    monkeypatch.setattr(jobinput, "PublicTransport", lambda: httpx.MockTransport(answer))
    monkeypatch.setattr("job_tracker.fetch.time.sleep", lambda s: None)
    with pytest.raises(TailorError, match="only ordinary https"):
        jobinput._fetch_text("http://a.example/job")
    assert [u for u, _ in seen if "robots" not in u] == ["https://a.example/job", "https://b.example/next"]
    assert not any(cookie for url, cookie in seen if "robots" not in url)


def test_tailoring_never_follows_robots_txt_to_a_device(monkeypatch):
    seen = []

    def answer(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://admin:admin@home.example:8080/reboot"})

    monkeypatch.setattr(jobinput, "PublicTransport", lambda: httpx.MockTransport(answer))
    with pytest.raises(TailorError, match="robots.txt"):
        jobinput._fetch_text("https://a.example/job")
    assert seen == ["https://a.example/robots.txt"]


@pytest.mark.parametrize("link, opened", [
    ("http://a.example/x", "https://a.example/x"), ("HTTP://a.example:80?q=1", "https://a.example?q=1"), ("https://a.example:443/x", "https://a.example:443/x"),
    ("https://a.example:80/x", None), ("http://a.example:8080/", None), ("https://me:pw@a.example/", None), ("http://me:pw@a.example:80/", None), ("ftp://a.example/", None), ("https://[bad", None), ("https:///x", None),
])  # fmt: skip
def test_which_links_tailoring_opens(link, opened):
    if opened:
        assert jobinput._as_https(link) == opened
    else:
        with pytest.raises(TailorError):
            jobinput._as_https(link)


def test_a_device_at_home_with_an_internet_address(monkeypatch):
    """IPv6 gives devices at home real internet addresses, in the same block as this Mac's own."""
    ours = ipaddress.ip_address("2600:1700:abcd:1200::10")
    monkeypatch.setattr(public_net, "_our_address", lambda to: ours if to.version == 6 else ipaddress.ip_address(HOME))
    may = lambda a: public_net.may_connect(ipaddress.ip_address(a))  # noqa: E731
    assert not may("2600:1700:abcd:1200::99") and not may("2600:1700:abcd:12ff::1") and not may(str(ours))
    assert may("2600:1700:abcd:1300::1") and may("2606:4700::1111") and may(PUBLIC)


def test_asking_which_address_is_ours_sends_nothing_and_never_fails():
    assert public_net._our_address(ipaddress.ip_address(SELF)) == ipaddress.ip_address(SELF)


def test_the_certificate_is_checked_against_the_name_not_the_address(names, monkeypatch):
    table, _ = names
    table["acme.example"] = [[PUBLIC]]
    asked = []

    class Stream(httpcore.NetworkStream):
        def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            asked.append((server_hostname, ssl_context.check_hostname))
            raise httpcore.ConnectError("far enough")

        def close(self): ...

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", lambda self, host, *a, **k: Stream())
    with httpx.Client(transport=public_net.PublicTransport()) as client, pytest.raises(httpx.ConnectError):
        client.get("https://acme.example/")
    assert asked == [("acme.example", True)]
