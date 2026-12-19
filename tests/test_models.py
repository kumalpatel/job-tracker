import pytest

from job_tracker.models import html_to_text, normalize_employment_type, safe_url, to_utc_iso, unique_locations


def test_html_to_text_keeps_structure():
    html = "<h3>About</h3><p>Hello&nbsp;<b>world</b>.</p><ul><li>One</li><li>Two</li></ul><script>x()</script>"
    assert html_to_text(html) == "About\n\nHello world.\n\n• One\n\n• Two"


def test_html_to_text_unescapes_greenhouse_style():
    assert html_to_text("&lt;p&gt;Fish &amp;amp; chips&lt;/p&gt;", unescape_first=True) == "Fish & chips"


@pytest.mark.parametrize("value", [None, ""])
def test_html_to_text_empty(value):
    assert html_to_text(value) == ""


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("FullTime", "full_time"),
        ("Full-time", "full_time"),
        ("PartTime", "part_time"),
        ("Intern", "internship"),
        ("Internship", "internship"),
        ("Contract to hire", "contract"),
        ("Temporary", "temporary"),
        ("Permanent", "full_time"),
        ("Volunteer", "unknown"),
        ("Full-time - International", "full_time"),
        ("Internal Transfer", "unknown"),
        ("Contemporary Art Team", "unknown"),
        ("Temp Full-time", "temporary"),
        ("Full-time (remote)", "full_time"),
        ("Co-op", "internship"),
        ("Contract-to-hire", "contract"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_employment_type(raw, expected):
    assert normalize_employment_type(raw) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("https://x.com/a", "https://x.com/a"),
        (" http://x.com ", "http://x.com"),
        ("javascript:alert(1)", None),
        ("/relative", None),
        ("mailto:a@b.c", None),
        (None, None),
        (42, None),
    ],
)
def test_safe_url(value, expected):
    assert safe_url(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-12-09T19:07:05-05:00", "2026-12-10T00:07:05+00:00"),
        ("2026-12-19T06:47:34.158+00:00", "2026-12-19T06:47:34+00:00"),
        ("2026-05-29", "2026-05-29T00:00:00+00:00"),
        ("2026-05-29T10:00:00Z", "2026-05-29T10:00:00+00:00"),
        (1605753685375, "2020-11-19T02:41:25+00:00"),
        ("garbage", None),
        (None, None),
        (True, None),
    ],
)
def test_to_utc_iso(value, expected):
    assert to_utc_iso(value) == expected


def test_unique_locations():
    assert unique_locations([" Phoenix,  AZ ", "Phoenix, AZ", "", None, 3, "Remote"]) == ("Phoenix, AZ", "Remote")
