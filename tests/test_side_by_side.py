"""Reading the job systems side by side (job_tracker/reading.py): each still gets one request at a time with
its own gap, nothing can hang the run, and everything comes out the same as reading one at a time.

The sites are pretend ones behind the real fetcher, on a clock that runs 50 times as fast (250 where a test only
needs rough times, like Workday's ten minutes of rest)."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from job_tracker import care, db, fetch, limits, reading, resume, score
from job_tracker.collectors.indeed import IndeedResult
from job_tracker.feed import dry_run, run_feed
from job_tracker.models import NormalizedJob

from .conftest import FakeEmbedder, every_company
from .workday_site import PHOENIX_FACETS, SECURITY_CHECK, page_of, posting

START = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
TITLES = ["Software Engineer", "Forklift Operator", "Data Engineer", "Senior Software Engineer", "Security Analyst", "Nurse"]


class FastClock(reading.Clock):
    def __init__(self, speed: float):
        self.speed = speed

    def now(self):
        return time.monotonic() * self.speed

    def wait(self, seconds, wake):
        wake.wait(seconds / self.speed)

    def get(self, results, seconds):
        return results.get(timeout=max(seconds, 0.0) / self.speed)

    def sleep(self, seconds):
        time.sleep(seconds / self.speed)


SYSTEM = {"boards-api.greenhouse.io": "greenhouse", "api.lever.co": "lever", "api.ashbyhq.com": "ashby", "apply.workable.com": "workable"}


class Web:
    """Every job system at once. Notes when each request began and ended, on the fast clock."""

    def __init__(self, clock, *, takes: float = 0.3, jobs: int = 6):
        self.clock, self.takes, self.jobs = clock, takes, jobs
        self.seen: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
        self.answers = {}
        """host → a function that answers instead (None: the usual)."""
        self.lock = threading.Lock()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, began = request.url.host, self.clock.now()
        system = SYSTEM.get(host, "workday" if host.endswith("myworkdayjobs.com") else host)
        try:
            if (other := self.answers.get(host)) and (answer := other(request)) is not None:
                return answer
            self.clock.sleep(self.takes)
            return self.answer(system, request)
        finally:
            with self.lock:
                self.seen[system].append((began, self.clock.now(), str(request.url)))

    def answer(self, system: str, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", headers={"Content-Type": "text/plain"})
        if system == "workday":
            rows = [posting(n, TITLES[n % len(TITLES)]) for n in range(self.jobs)]
            if request.method == "POST":
                if not json.loads(request.content)["appliedFacets"]:
                    return httpx.Response(200, json={"total": 99, "jobPostings": rows[:1], "facets": PHOENIX_FACETS})
                return httpx.Response(200, json={"total": len(rows), "jobPostings": rows})
            n = int(path.rpartition("_R-")[2])
            return httpx.Response(200, json=page_of({"title": TITLES[n % len(TITLES)]}))
        slug = next((s for s in re.split(r"[/?]", str(request.url)) if re.fullmatch(r"(acme|found)\d+", s)), "x")
        text = "Build services in Go and Python."
        if system == "greenhouse":
            return httpx.Response(200, json={"jobs": [{"id": f"{slug}{n}", "title": t, "absolute_url": f"https://boards.greenhouse.io/{slug}/{n}", "content": text, "location": {"name": "Phoenix, AZ"}} for n, t in self.titles()]})
        if system == "lever":
            return httpx.Response(200, json=[{"id": f"{slug}{n}", "text": t, "hostedUrl": f"https://jobs.lever.co/{slug}/{n}", "descriptionPlain": text, "categories": {"location": "Phoenix, AZ"}} for n, t in self.titles()])
        if system == "ashby":
            return httpx.Response(200, json={"jobs": [{"id": f"{slug}{n}", "title": t, "jobUrl": f"https://jobs.ashbyhq.com/{slug}/{n}", "descriptionPlain": text, "location": "Phoenix, AZ"} for n, t in self.titles()]})
        return httpx.Response(404)

    def titles(self):
        return [(n, TITLES[n % len(TITLES)]) for n in range(self.jobs)]

    def fetcher(self, system: str | None = None) -> fetch.PoliteFetcher:
        f = fetch.PoliteFetcher(httpx.Client(transport=httpx.MockTransport(self)), clock=self.clock.now, sleep=self.clock.sleep,
                                jitter=lambda: 0.0, may_ask=fetch.is_board_address)  # fmt: skip
        if system:
            f.keep_to(system)
        return f


@pytest.fixture
def clock(monkeypatch, request):
    c = FastClock(getattr(request, "param", 50.0))
    monkeypatch.setattr(reading, "CLOCK", c)
    return c


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "s.db")
    yield c
    c.close()


def companies(conn, **sizes):
    """The same names everywhere, so one company's jobs are on several systems: duplicates."""
    db.sync_seed_companies(conn, [{"name": f"Acme {i}", "ats": ats, "slug": f"acme{i}" + (f".wd{i % 2 + 1}/x" if ats == "workday" else ""), "tags": []}
                                  for ats, n in sizes.items() for i in range(n)])  # fmt: skip


def indeed_jobs(*, stop=None):
    return IndeedResult(searches_run=1, jobs=[
        NormalizedJob(source="indeed", ats=None, external_id=f"in{n}", company=f"Acme {n % 4}", title=t, locations=("Phoenix, AZ",),
                      description="Build services in Go and Python.", url=f"https://www.indeed.com/viewjob?jk={n}", apply_url=link)
        for n, (t, link) in enumerate([(TITLES[0], None), (TITLES[2], "https://jobs.lever.co/found1/1"), (TITLES[0], "https://jobs.ashbyhq.com/found2/2"), (TITLES[4], None)])
    ])  # fmt: skip


def at(day: float):
    return lambda: (START + timedelta(days=day)).isoformat(timespec="seconds")


def everything(conn) -> dict:
    """What a run left, keyed by what doesn't depend on the order it was stored in."""
    key = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT id, source, external_id FROM jobs")}
    skip = {"id", "company_id", "duplicate_of", "repost_of"}
    jobs = {}
    for r in conn.execute("SELECT j.*, s.score, s.reasons, s.red_flags FROM jobs j LEFT JOIN job_scores s ON s.job_id = j.id"):
        row = {k: r[k] for k in r.keys() if k not in skip}
        jobs[key[r["id"]]] = row | {"duplicate_of": key.get(r["duplicate_of"]), "repost_of": key.get(r["repost_of"])}
    names = [tuple(r) for r in conn.execute("SELECT ats, slug, name, added_via, blocked_runs, last_job_count, left_over_at FROM companies ORDER BY ats, slug")]
    return {"jobs": jobs, "companies": names}


def test_the_same_scores_filters_and_duplicates_as_one_at_a_time(tmp_path, clock):
    def after(name: str, *, side_by_side: bool, slow: str | None = None) -> dict:
        conn = db.connect(tmp_path / f"{name}.db")
        companies(conn, greenhouse=4, lever=4, ashby=4, workday=3)
        for day in range(3):
            web = Web(clock, takes=0.05, jobs=6 - day)  # one posting goes away each day
            if slow:
                web.answers = {h: (lambda r: time.sleep(0.01)) for h, s in SYSTEM.items() if s == slow}
            how = {"fetcher_for": web.fetcher} if side_by_side else {"fetcher": web.fetcher()}
            summary = run_feed(conn, **how, indeed_fn=indeed_jobs, now=at(day), pick=every_company)
            assert summary.status == "ok" and not summary.left_over
        cv = tmp_path / "resume.md"
        cv.write_text("# T\n\n## Skills\n\n- Languages: Python, Go\n")
        score.score_all(conn, resume.load(cv), FakeEmbedder(), now=START + timedelta(days=3))
        out = everything(conn)
        conn.close()
        return out

    one = after("one", side_by_side=False)
    assert sum(j["duplicate_of"] is not None for j in one["jobs"].values()) > 5 and any(j["score"] for j in one["jobs"].values())
    assert {c[1] for c in one["companies"] if c[3] == "harvest"} == {"found1", "found2"}
    for slow in (None, "greenhouse", "ashby"):  # whichever answers last
        assert after(f"side-{slow}", side_by_side=True, slow=slow) == one


@pytest.mark.parametrize("clock", [10.0], indirect=True)  # slow enough to measure a second
def test_each_system_gets_one_request_at_a_time_and_workday_a_second_between(conn, clock):
    companies(conn, greenhouse=5, lever=5, ashby=5, workday=2)
    web = Web(clock)
    began = clock.now()
    run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    took = clock.now() - began
    for system, seen in web.seen.items():
        seen.sort()
        gaps = [b[0] - a[0] for a, b in zip(seen, seen[1:])]
        assert all(a[1] <= b[0] for a, b in zip(seen, seen[1:])), system  # never two at once
        assert min(gaps) >= 0.9, system  # and a second from one to the next
    first = {s: min(x[0] for x in seen) for s, seen in web.seen.items()}
    assert set(first) == {"greenhouse", "lever", "ashby", "workday"} and max(first.values()) - min(first.values()) < 5  # side by side
    assert took < sum(seen[-1][1] - seen[0][0] for seen in web.seen.values()) * 0.8


def test_a_line_asks_only_its_own_system(clock):
    f = Web(clock).fetcher("lever")
    with pytest.raises(fetch.FetchError):
        f.get_json("https://boards-api.greenhouse.io/v1/boards/acme1/jobs")
    f.get_json("https://api.lever.co/v0/postings/acme1?mode=json")


# ---------------- Time ----------------


def test_a_site_that_never_answers_holds_up_nothing(conn, clock, monkeypatch):
    monkeypatch.setattr(limits, "READ_FOR_S", 60)
    monkeypatch.setattr(limits, "FINISH_S", 10)
    companies(conn, greenhouse=3, lever=3)
    web, let_go = Web(clock), threading.Event()
    web.answers["api.lever.co"] = lambda r: let_go.wait(20) and None
    began = clock.now()
    summary = run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    assert clock.now() - began < 60 + 10 + 60
    assert reading.still_going()
    let_go.set()
    assert summary.status == "partial" and summary.left_over == ["lever/acme1", "lever/acme2"]
    rows = {r["slug"]: (r["ok"], r["error"]) for r in conn.execute("SELECT c.slug, ok, error FROM run_sources JOIN companies c ON c.id = company_id WHERE ats = 'lever'")}
    assert rows == {"acme0": (0, "no answer in the 1 minutes a run reads")}
    assert conn.execute("SELECT COUNT(*) FROM jobs WHERE source = 'greenhouse'").fetchone()[0] == 18
    assert conn.execute("SELECT status, left_over, finished_at IS NOT NULL FROM runs").fetchone()[:] == ("partial", 2, 1)


def test_what_there_is_no_time_for_goes_first_next_time_and_loses_nothing(conn, clock, monkeypatch):
    companies(conn, workday=2, lever=8)
    run_feed(conn, fetcher_for=Web(clock).fetcher, now=at(0))
    before = {r[0]: r[1] for r in conn.execute("SELECT external_id, missed_runs FROM jobs")}
    monkeypatch.setattr(limits, "READ_FOR_S", 5)
    web = Web(clock, takes=0.9, jobs=0)  # everything looks gone, but not every board is read
    summary = run_feed(conn, fetcher_for=web.fetcher, now=at(1), pick=every_company)
    read = {r[0] for r in conn.execute("SELECT c.id FROM run_sources rs JOIN companies c ON c.id = company_id WHERE run_id = 2 AND complete = 1")}
    left = {r["id"]: r["left_over_at"] for r in conn.execute("SELECT id, left_over_at FROM companies WHERE left_over_at IS NOT NULL")}
    assert summary.left_over and set(left.values()) == {at(1)()}
    for r in conn.execute("SELECT company_id, external_id, missed_runs, listing_closed_at FROM jobs"):
        assert r["missed_runs"] == before[r["external_id"]] + (r["company_id"] in read and r["company_id"] not in left) and r["listing_closed_at"] is None
    monkeypatch.setattr(limits, "READ_FOR_S", 720)
    web = Web(clock)
    run_feed(conn, fetcher_for=web.fetcher, now=at(2))
    order = [re.search(r"postings/(\w+)", u)[1] for _, _, u in sorted(web.seen["lever"]) if "postings/" in u]
    waiting = [s.partition("/")[2] for s in summary.left_over if s.startswith("lever/")]
    assert waiting and order[: len(waiting)] == waiting
    assert conn.execute("SELECT COUNT(*) FROM companies WHERE left_over_at IS NOT NULL").fetchone()[0] == 0


def test_a_workday_company_cut_off_keeps_what_was_read(conn, clock, monkeypatch):
    companies(conn, workday=1)
    monkeypatch.setattr(limits, "READ_FOR_S", 7)
    run_feed(conn, fetcher_for=Web(clock, jobs=30).fetcher, now=at(0))
    row = conn.execute("SELECT ok, complete, note, error FROM run_sources").fetchone()
    assert tuple(row) == (1, 0, "the check ran out of time, so it goes first next time", None)
    company = conn.execute("SELECT left_over_at, last_read_at, last_error FROM companies").fetchone()
    assert tuple(company) == (at(0)(), None, None)
    assert 0 < conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] < 30
    monkeypatch.setattr(limits, "READ_FOR_S", 720)
    run_feed(conn, fetcher_for=Web(clock, jobs=30).fetcher, now=at(1))
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 30


class _Dribble(httpx.SyncByteStream):
    def __iter__(self):
        while True:
            time.sleep(0.02)
            yield b" "


def test_an_answer_that_never_ends_is_given_up_after_a_while(conn, clock):
    companies(conn, lever=2, ashby=2)
    web = Web(clock)
    web.answers["api.lever.co"] = lambda r: httpx.Response(200, stream=_Dribble()) if "acme0" in str(r.url) else None
    began = clock.now()
    summary = run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    assert clock.now() - began < limits.ONE_REQUEST_S + 60
    assert summary.errors == ["lever/acme0: its answer took longer than 120 seconds"] and summary.jobs_found == 18


def test_indeed_out_of_time_keeps_what_it_has_and_isnt_complete(conn, clock, monkeypatch):
    from job_tracker.collectors import indeed

    monkeypatch.setattr(limits, "READ_FOR_S", 30)
    searches = []
    _FOUND = {"id": "in-1", "title": "Data Analyst", "company": "Acme", "location": "Phoenix, AZ", "job_url": "https://www.indeed.com/viewjob?jk=1"}

    def slow(*, stop=None):
        def scrape(**k):
            searches.append(k)
            clock.sleep(3)
            return [_FOUND]

        return indeed.collect_all(scrape_fn=scrape, stop=stop)

    summary = run_feed(conn, fetcher_for=Web(clock).fetcher, indeed_fn=slow, now=at(0))
    assert 2 <= len(searches) <= 6 and "out of time" in summary.errors[0]
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1  # what was found stays


# ---------------- Stopping, crashing, saving ----------------


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_stopping_halfway_closes_the_run_and_counts_nothing_as_missed(conn, clock, stop):
    companies(conn, lever=3, greenhouse=3)
    run_feed(conn, fetcher_for=Web(clock).fetcher, now=at(0))
    calls = []

    def progress(stage, done, total):
        calls.append(done)
        if done == 2:
            raise stop

    with pytest.raises(stop):
        run_feed(conn, fetcher_for=Web(clock, jobs=0).fetcher, now=at(1), pick=every_company, progress=progress)
    assert conn.execute("SELECT status, error FROM runs WHERE id = 2").fetchone()[:] == ("failed", "interrupted")
    assert conn.execute("SELECT MAX(missed_runs) FROM jobs").fetchone()[0] == 0
    time.sleep(0.2)
    assert not [t for t in threading.enumerate() if t.name.startswith("line-") and t not in reading._left_behind]


def test_a_bug_in_a_line_ends_the_run_instead_of_hanging_it(conn, clock, monkeypatch):
    companies(conn, workday=1)
    monkeypatch.setattr(care.WorkdayCare, "asked", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run_feed(conn, fetcher_for=Web(clock).fetcher, now=at(0))
    assert conn.execute("SELECT status, error FROM runs").fetchone()[:] == ("failed", "ZeroDivisionError: division by zero")


def test_a_change_made_in_the_dashboard_meanwhile_wins(conn, clock):
    companies(conn, lever=6, greenhouse=6, ashby=6)
    run_feed(conn, fetcher_for=Web(clock).fetcher, now=at(0))
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    ids = [r[0] for r in conn.execute("SELECT id FROM jobs WHERE role_family IS NOT NULL LIMIT 20")]
    slowest, done = [0.0], threading.Event()

    def dashboard():
        other = sqlite3.connect(path, timeout=5)
        for i in ids:
            t0 = time.monotonic()
            with other:
                other.execute("UPDATE jobs SET status = 'saved', status_changed_at = 'mine' WHERE id = ?", (i,))
                other.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'saved', 'mine')", (i,))
            slowest[0] = max(slowest[0], time.monotonic() - t0)
            time.sleep(0.005)
        other.close()
        done.set()

    t = threading.Thread(target=dashboard)
    t.start()
    summary = run_feed(conn, fetcher_for=Web(clock).fetcher, now=at(1), pick=every_company)
    t.join()
    assert done.is_set() and summary.status == "ok" and slowest[0] < 2
    assert {tuple(r) for r in conn.execute(f"SELECT status, status_changed_at FROM jobs WHERE id IN ({','.join(map(str, ids))})")} == {("saved", "mine")}


# ---------------- Workday care ----------------

FASTER = pytest.mark.parametrize("clock", [250.0], indirect=True)


def refuse(headers=None):
    return lambda r: httpx.Response(429, html=SECURITY_CHECK, headers=headers) if r.method == "POST" else None


def host(i: int) -> str:
    return f"acme{i}.wd{i % 2 + 1}.myworkdayjobs.com"


def asked(web: Web) -> dict[str, float]:
    """Company → when it was first asked."""
    out: dict[str, float] = {}
    for began, _, url in sorted(web.seen["workday"]):
        out.setdefault(re.match(r"https://(\w+)\.", url)[1], began)
    return out


@FASTER
def test_after_a_block_the_group_rests_and_the_others_go_on(conn, clock):
    companies(conn, workday=6)
    web = Web(clock, jobs=1)
    web.answers[host(0)] = refuse()  # wd1: 0, 2, 4
    began = clock.now()
    summary = run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    when = asked(web)
    blocked_at = when["acme0"]
    assert max(when[c] for c in ("acme1", "acme3", "acme5")) < blocked_at + 120  # wd2 goes on
    assert min(when[c] for c in ("acme2", "acme4")) >= blocked_at + 600  # wd1 rests ten minutes
    assert summary.left_over == [] and clock.now() - began < limits.READ_FOR_S
    assert conn.execute("SELECT blocked_runs FROM companies WHERE slug LIKE 'acme0%'").fetchone()[0] == 1


@FASTER
def test_a_second_block_ends_the_group_and_a_third_company_ends_workday(conn, clock):
    companies(conn, workday=8)
    run_feed(conn, fetcher_for=Web(clock, jobs=1).fetcher, now=at(0))
    web = Web(clock, jobs=1)
    for i in (0, 2, 1):  # wd1 twice; then wd2, the third company
        web.answers[host(i)] = refuse()
    order = {f"acme{i}.wd{i % 2 + 1}/x": n for n, i in enumerate((0, 3, 2, 4, 6, 1, 5, 7))}

    def pick(c, sources, now):
        picked = every_company(c, sources, now)
        picked.companies.sort(key=lambda co: order[co.slug])
        return picked

    summary = run_feed(conn, fetcher_for=web.fetcher, now=at(1), pick=pick)
    # 0 blocks (wd1 rests), 3 is fine, 1 blocks (wd2 rests too), then 2 is the third: Workday is over.
    assert set(asked(web)) == {"acme0", "acme3", "acme1", "acme2"}
    assert sorted(summary.left_over) == [f"workday/acme{i}.wd{i % 2 + 1}/x" for i in (4, 5, 6, 7)]
    assert conn.execute("SELECT MAX(missed_runs) FROM jobs").fetchone()[0] == 0
    blocked = {r[0]: r[1] for r in conn.execute("SELECT substr(slug, 1, 5), blocked_runs FROM companies")}
    assert blocked == {f"acme{i}": int(i in (0, 1, 2)) for i in range(8)}  # not asked isn't blocked
    again = Web(clock, jobs=1)
    run_feed(conn, fetcher_for=again.fetcher, now=at(1.2))
    assert not again.seen["workday"]  # a Refresh the same day leaves Workday alone
    tomorrow = Web(clock, jobs=1)
    run_feed(conn, fetcher_for=tomorrow.fetcher, now=at(2))
    assert set(list(asked(tomorrow))[:4]) == {"acme4", "acme5", "acme6", "acme7"}


@FASTER
def test_a_long_retry_after_is_kept_into_the_next_days(conn, clock):
    companies(conn, workday=4)
    web = Web(clock, jobs=1)
    web.answers[host(0)] = refuse({"Retry-After": str(3 * 86400)})
    summary = run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    assert set(asked(web)) == {"acme0", "acme1", "acme3"} and summary.left_over == ["workday/acme2.wd1/x"]
    kept = conn.execute("SELECT ask_after FROM companies WHERE slug LIKE 'acme0%'").fetchone()[0]
    assert kept == at(3)()
    for day, wd1 in ((1, False), (2, False), (3.1, True)):
        web = Web(clock, jobs=1)
        run_feed(conn, fetcher_for=web.fetcher, now=at(day), pick=every_company)
        assert ("acme0" in asked(web), "acme2" in asked(web)) == (wd1, wd1)
        assert "acme1" in asked(web)
    assert conn.execute("SELECT blocked_runs FROM companies WHERE slug LIKE 'acme0%'").fetchone()[0] == 0  # it answered


def test_a_silly_retry_after_doesnt_end_a_group_for_good():
    now = START
    assert care.ask_after(now, 1e300) == now + timedelta(days=limits.LONGEST_REST_DAYS)


@FASTER
def test_a_dry_run_keeps_to_it_too(clock):
    web = Web(clock, jobs=1)
    web.answers[host(0)] = refuse()
    web.answers[host(1)] = refuse()
    web.answers[host(2)] = refuse()
    rows = [{"name": f"A{i}", "ats": "workday", "slug": f"acme{i}.wd{i % 2 + 1}/x"} for i in range(6)]
    summary = dry_run(rows, fetcher_for=web.fetcher)
    assert len(asked(web)) == 3 and len(summary.left_over) == 3


@FASTER
def test_a_block_whose_page_never_ends_or_is_cut_off_is_still_a_block(conn, clock):
    companies(conn, workday=4)

    class CutOff(httpx.SyncByteStream):
        def __iter__(self):
            yield b"<html>"
            raise httpx.ReadError("connection reset")

    web = Web(clock, jobs=1)
    web.answers[host(0)] = lambda r: httpx.Response(403, stream=_Dribble()) if r.method == "POST" else None
    web.answers[host(1)] = lambda r: httpx.Response(429, stream=CutOff(), headers={"Retry-After": "86400"}) if r.method == "POST" else None
    run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    per = {c: [u for _, _, u in web.seen["workday"] if f"//{c}." in u and "robots" not in u] for c in ("acme0", "acme1")}
    assert {c: len(u) for c, u in per.items()} == {"acme0": 1, "acme1": 1}  # never asked again
    assert [r[0] for r in conn.execute("SELECT blocked_runs FROM companies ORDER BY id")] == [1, 1, 0, 0]
    assert conn.execute("SELECT ask_after FROM companies WHERE slug LIKE 'acme1%'").fetchone()[0] == at(1)()


def test_a_board_that_asks_for_a_long_wait_isnt_asked_again(conn, clock):
    companies(conn, greenhouse=4, lever=2)
    web = Web(clock)
    web.answers["boards-api.greenhouse.io"] = lambda r: httpx.Response(429, headers={"Retry-After": "86400"}) if "/jobs" in r.url.path else None
    run_feed(conn, fetcher_for=web.fetcher, now=at(0))
    assert len([u for _, _, u in web.seen["greenhouse"] if "/jobs" in u]) == 1 and len(web.seen["lever"]) > 1


def test_an_answer_that_is_far_too_big_is_given_up(conn, clock, monkeypatch):
    monkeypatch.setattr(limits, "LARGEST_ANSWER", 10_000)
    companies(conn, lever=1)
    web = Web(clock)
    web.answers["api.lever.co"] = lambda r: httpx.Response(200, content=b" " * 20_000) if "postings" in str(r.url) else None
    assert "its answer was over" in run_feed(conn, fetcher_for=web.fetcher, now=at(0)).errors[0]


def test_indeed_stuck_in_one_search_keeps_the_earlier_ones(conn, clock, monkeypatch):
    from job_tracker.collectors import indeed

    monkeypatch.setattr(limits, "READ_FOR_S", 20)
    monkeypatch.setattr(limits, "FINISH_S", 5)
    calls, let_go = [], threading.Event()

    def stuck(*, stop=None, into=None):
        def scrape(**k):
            calls.append(k)
            if len(calls) == 2:
                let_go.wait(20)
            return [{"id": "in-1", "title": "Data Analyst", "company": "Acme", "location": "Phoenix, AZ", "job_url": "https://www.indeed.com/viewjob?jk=1"}]

        return indeed.collect_all(scrape_fn=scrape, stop=stop, into=into)

    summary = run_feed(conn, fetcher_for=Web(clock).fetcher, indeed_fn=stuck, now=at(0))
    assert reading.left_behind() >= {"indeed"}
    let_go.set()
    assert summary.jobs_found == 1 and "never answered" in summary.errors[0]


# ---------------- Jobs added by hand ----------------


def test_a_block_on_an_added_job_rests_its_server_in_the_next_run(conn, clock):
    from job_tracker.posting import _cant

    companies(conn, workday=2)
    now = datetime.now(UTC)
    exc = _cant(fetch.Blocked("the site refused us (HTTP 429)", url="u", status=429, retry_after=7200))
    assert (exc.why, exc.blocked, exc.retry_after) == ("refused", True, 7200)
    care.remember(conn, "acme0.wd1/x", now, exc.retry_after)
    after = care.WorkdayCare.from_history(conn, now)
    assert 7100 < after.free_at("wd1") <= 7200 and after.free_at("wd2") == 0.0
    care.remember(conn, "acme1.wd2/x", now, None)
    assert 590 < care.WorkdayCare.from_history(conn, now).free_at("wd2") <= 600 and care.WorkdayCare.from_history(conn, now).free_at("wd1") > 7100
    care.remember(conn, "acme0.wd1/x", now, None)  # the group's second block that day
    assert care.WorkdayCare.from_history(conn, now).free_at("wd1") is None
    assert care.WorkdayCare.from_history(conn, now + timedelta(days=1)).free_at("wd1") == 0.0
