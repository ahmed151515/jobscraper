from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone

import pytest

from jobscraper.config import WuzzufSourceConfig
from jobscraper.errors import SourceError
from jobscraper.wuzzuf import (
    MAX_PAGES,
    SOURCE_KEY,
    HttpResponse,
    fetch_wuzzuf,
    parse_cairo_timestamp,
    strip_html,
)


def _job_item(
    job_id: str,
    *,
    title: str = "Senior Backend Engineer",
    slug: str | None = None,
    status: str = "active",
    posted_at: str = "12/21/2026 21:55:35",
    expire_at: str | None = "01/21/2027 21:55:35",
    company_id: str | None = "comp-1",
    hide_company: bool = False,
    hide_salary: bool = False,
    salary: dict | None = None,
    description: str = "<p>Build <strong>reliable</strong> APIs &amp; services.</p>",
    requirements: str = "<ul><li>3+ years Python</li><li>SQL &amp; Redis</li></ul>",
    country_code: str = "EG",
    country_name: str = "Egypt",
    city: str = "Cairo",
    area: str = "Maadi",
    workplace: str = "hybrid",
    career_level: str = "Experienced",
    exp_min: int | None = 3,
    exp_max: int | None = 6,
    work_types: list | None = None,
    work_roles: list | None = None,
    uri: str | None = None,
) -> dict:
    if salary is None:
        salary = {
            "min": 30000,
            "max": 50000,
            "currency": "EGP",
            "period": "month",
            "additionalDetails": "Net",
            "isPaid": True,
        }
    return {
        "type": "job",
        "id": job_id,
        "attributes": {
            "title": title,
            "slug": slug if slug is not None else f"{job_id}-role-company",
            "uri": uri,
            "status": status,
            "postedAt": posted_at,
            "expireAt": expire_at,
            "hideCompany": hide_company,
            "hideSalary": hide_salary,
            "salary": salary,
            "description": description,
            "requirements": requirements,
            "location": {
                "country": {"code": country_code, "name": country_name},
                "city": {"name": city},
                "area": {"name": area},
            },
            "workplaceArrangement": {"name": workplace},
            "careerLevel": {"name": career_level},
            "workExperienceYears": {"min": exp_min, "max": exp_max},
            "workTypes": work_types
            if work_types is not None
            else [{"name": "Full Time"}],
            "workRoles": work_roles
            if work_roles is not None
            else [{"id": 1, "name": "IT/Software Development"}],
        },
        "relationships": {
            "company": {"data": {"type": "company", "id": company_id}}
            if company_id
            else {"data": None}
        },
    }


def _json_response(payload: dict, *, status: int = 200, use_gzip: bool = False) -> HttpResponse:
    raw = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/vnd.api+json"}
    if use_gzip:
        raw = gzip.compress(raw)
        headers["Content-Encoding"] = "gzip"
    return HttpResponse(status=status, headers=headers, body=raw)


def _utc_epoch(year: int, month: int, day: int, hour: int, minute: int, second: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc).timestamp())


def test_parse_cairo_timestamp_winter_and_summer_dst():
    # Dec 21, 2026 21:55:35 Cairo (EET, UTC+2) -> 19:55:35 UTC
    assert parse_cairo_timestamp("12/21/2026 21:55:35") == _utc_epoch(
        2026, 12, 21, 19, 55, 35
    )
    # Jul 15, 2026 12:00:00 Cairo (EEST, UTC+3) -> 09:00:00 UTC
    assert parse_cairo_timestamp("07/15/2026 12:00:00") == _utc_epoch(
        2026, 7, 15, 9, 0, 0
    )
    # ISO 8601 with explicit offset
    assert parse_cairo_timestamp("2026-12-21T21:55:35+02:00") == _utc_epoch(
        2026, 12, 21, 19, 55, 35
    )
    # Unparseable / empty -> None
    assert parse_cairo_timestamp("") is None
    assert parse_cairo_timestamp(None) is None
    assert parse_cairo_timestamp("not-a-date") is None


def test_strip_html_cleans_tags_entities_and_scripts():
    raw = (
        "<style>.x{color:red}</style>"
        "<script>alert(1)</script>"
        "<p>Hello &amp; <b>welcome</b></p>"
        "<ul><li>One</li><li>Two &lt;3</li></ul>"
    )
    cleaned = strip_html(raw)
    assert "alert(1)" not in cleaned
    assert ".x{color:red}" not in cleaned
    assert "Hello & welcome" in cleaned
    assert "- One" in cleaned
    assert "- Two <3" in cleaned
    assert "<p>" not in cleaned


def test_fetch_wuzzuf_parses_metadata_gzip_headers_and_caches_companies(db):
    requests_seen: list[tuple[str, dict[str, str], float]] = []

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        requests_seen.append((url, headers, timeout))
        if "/api/job?" in url:
            return _json_response(
                {
                    "data": [
                        _job_item("job-1", company_id="comp-1", work_roles=[{"name": "IT/Software Development"}]),
                        _job_item(
                            "job-2",
                            title="Senior Accountant",
                            company_id="comp-1",
                            hide_salary=True,
                            work_roles=[{"name": "Accounting/Finance"}],
                            posted_at="12/21/2026 21:50:00",
                        ),
                        _job_item("job-3", status="closed", company_id="comp-2"),
                        _job_item(
                            "job-4",
                            title="HR Specialist",
                            company_id="comp-3",
                            hide_company=True,
                            work_roles=[{"name": "Human Resources"}],
                            posted_at="12/21/2026 21:45:00",
                        ),
                        _job_item(
                            "job-5",
                            title="Sales Rep",
                            company_id="comp-fail",
                            slug="",
                            uri="https://wuzzuf.net/jobs/p/sales-fallback",
                            expire_at="invalid-format",
                            posted_at="12/21/2026 21:40:00",
                            work_roles=[{"name": "Sales/Retail"}],
                        ),
                    ]
                },
                use_gzip=True,
            )
        if url.endswith("/api/company/comp-1"):
            return _json_response({"data": {"id": "comp-1", "attributes": {"name": "Acme Corp"}}})
        if url.endswith("/api/company/comp-fail"):
            return HttpResponse(status=500, headers={}, body=b"boom")
        raise AssertionError(f"Unexpected URL: {url}")

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=50, page_size=25, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert summary.new_posts == 4
    assert summary.skipped_seen == 0
    assert summary.fetched == 5
    assert summary.completed is True

    # Request shape and headers
    first_url, first_headers, first_timeout = requests_seen[0]
    assert first_url == "https://wuzzuf.net/api/job?page[limit]=25&page[offset]=0&sort=-postedAt"
    assert first_headers["Accept"] == "application/vnd.api+json"
    assert "gzip" in first_headers["Accept-Encoding"]
    assert first_headers["Referer"] == "https://wuzzuf.net/"
    assert "User-Agent" in first_headers
    assert first_timeout == 20.0
    assert "include=company" not in first_url
    assert "/feeds/all-jobs.xml" not in first_url

    # Company lookup cache: comp-1 fetched ONCE; comp-3 skipped (hideCompany=True); comp-2 skipped (closed)
    company_urls = [url for url, _, _ in requests_seen if "/api/company/" in url]
    assert company_urls == [
        "https://wuzzuf.net/api/company/comp-1",
        "https://wuzzuf.net/api/company/comp-fail",
    ]

    with db.connection() as conn:
        rows = {
            row["external_id"]: dict(row)
            for row in conn.execute(
                """
                SELECT ps.external_id, p.*
                FROM post_sources ps
                JOIN posts p ON p.hash = ps.post_hash
                WHERE ps.source_key = ?
                """,
                (SOURCE_KEY,),
            ).fetchall()
        }

    assert set(rows.keys()) == {"job-1", "job-2", "job-4", "job-5"}

    j1 = rows["job-1"]
    assert j1["title"] == "Senior Backend Engineer"
    assert j1["company"] == "Acme Corp"
    assert j1["url"] == "https://wuzzuf.net/jobs/p/job-1-role-company"
    assert j1["location"] == "Maadi, Cairo, Egypt"
    assert j1["work_mode"] == "hybrid"
    assert j1["career_level"] == "Experienced"
    assert j1["work_type"] == "Full Time"
    assert j1["categories"] == "IT/Software Development"
    assert j1["salary"] == "30000-50000 EGP/month (Net)"
    assert j1["published_at"] == _utc_epoch(2026, 12, 21, 19, 55, 35)
    assert j1["expires_at"] == _utc_epoch(2027, 1, 21, 19, 55, 35)
    assert "Title: Senior Backend Engineer" in j1["content"]
    assert "Company: Acme Corp" in j1["content"]
    assert "Location: Maadi, Cairo, Egypt" in j1["content"]
    assert "Work mode: hybrid" in j1["content"]
    assert "Career level: Experienced" in j1["content"]
    assert "Experience: 3-6 years" in j1["content"]
    assert "Work type: Full Time" in j1["content"]
    assert "Categories: IT/Software Development" in j1["content"]
    assert "Salary: 30000-50000 EGP/month (Net)" in j1["content"]
    assert "Build reliable APIs & services." in j1["content"]
    assert "- 3+ years Python" in j1["content"]

    j2 = rows["job-2"]
    assert j2["company"] == "Acme Corp"
    assert j2["salary"] is None
    assert "Salary:" not in j2["content"]
    assert j2["categories"] == "Accounting/Finance"

    j4 = rows["job-4"]
    assert j4["company"] is None
    assert "Company:" not in j4["content"]

    j5 = rows["job-5"]
    assert j5["company"] is None
    assert j5["expires_at"] is None
    assert j5["url"] == "https://wuzzuf.net/jobs/p/sales-fallback"

    # Cursor advanced on clean sweep
    source = db.get_source(SOURCE_KEY)
    assert source["cursor"] == str(_utc_epoch(2026, 12, 21, 19, 55, 35))
    assert source["last_error"] is None


def test_refetch_skips_seen_ids_before_company_lookup_and_stops_on_seen_page(db):
    db.upsert_source(SOURCE_KEY, name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.save_external_post(SOURCE_KEY, "seen-1", "Original text", title="Original")
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: original",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    calls: list[str] = []

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        calls.append(url)
        if "page[offset]=0" in url:
            return _json_response(
                {
                    "data": [
                        _job_item("seen-1", title="Modified Title", company_id="comp-never"),
                        _job_item("seen-1", title="Duplicate In Same Page", company_id="comp-never"),
                    ]
                }
            )
        raise AssertionError(f"Should not fetch beyond seen page or company: {url}")

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=50, page_size=1, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert summary.new_posts == 0
    assert summary.skipped_seen == 2
    assert len(calls) == 1
    assert db.counts().unreviewed == 1
    assert db.counts().pending == 0


def test_watermark_overlap_window_stops_pagination(db):
    cursor = _utc_epoch(2026, 12, 21, 19, 50, 0)
    db.upsert_source(SOURCE_KEY, name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.update_source_state(SOURCE_KEY, cursor=str(cursor))

    calls: list[str] = []

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        calls.append(url)
        if "page[offset]=0" in url:
            return _json_response(
                {
                    "data": [
                        # 200s before cursor -> WITHIN 5-min overlap -> MUST save
                        _job_item("inside-overlap", company_id=None, posted_at="12/21/2026 21:46:40"),
                        # 301s before cursor -> BEFORE 5-min overlap -> MUST stop
                        _job_item("too-old", company_id=None, posted_at="12/21/2026 21:44:59"),
                    ]
                }
            )
        raise AssertionError(f"Unexpected page fetch: {url}")

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=50, page_size=2, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert summary.new_posts == 1
    assert db.existing_external_ids(SOURCE_KEY) == {"inside-overlap"}
    assert len(calls) == 1
    # Cursor stays >= previous cursor
    assert int(db.get_source(SOURCE_KEY)["cursor"]) == cursor


def test_max_new_per_run_and_max_pages_do_not_advance_cursor(db):
    calls = 0

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        offset = int(url.split("page[offset]=")[1].split("&")[0])
        return _json_response(
            {
                "data": [
                    _job_item(
                        f"job-{offset + i}",
                        title=f"Role {offset + i}",
                        company_id=None,
                    )
                    for i in range(10)
                ]
            }
        )

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=5, page_size=10, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)
    assert summary.new_posts == 5
    assert summary.truncated is True
    assert db.get_source(SOURCE_KEY)["cursor"] is None

    # Now test MAX_PAGES cap with large max_new_per_run
    calls = 0
    cfg_pages = WuzzufSourceConfig(enabled=True, max_new_per_run=1000, page_size=10, request_delay_seconds=0.0)
    summary_pages = fetch_wuzzuf(db, cfg_pages, transport=transport, sleep=lambda _s: None)
    assert calls == MAX_PAGES
    assert summary_pages.truncated is True
    assert db.get_source(SOURCE_KEY)["cursor"] is None


@pytest.mark.parametrize(
    "response_or_exc,match",
    [
        (HttpResponse(status=403, headers={}, body=b"Forbidden"), "403"),
        (HttpResponse(status=429, headers={}, body=b"Too Many Requests"), "429"),
        (
            HttpResponse(
                status=200,
                headers={"Content-Type": "text/html"},
                body=b"<html><body>Just a moment...</body></html>",
            ),
            "HTML",
        ),
        (
            HttpResponse(
                status=200,
                headers={"Content-Type": "application/vnd.api+json"},
                body=b"{not-json",
            ),
            "JSON",
        ),
        (
            HttpResponse(
                status=200,
                headers={"Content-Type": "application/vnd.api+json"},
                body=b'{"unexpected": true}',
            ),
            "JSON",
        ),
    ],
)
def test_error_responses_raise_source_error_without_retries_or_cursor_advance(
    db, response_or_exc, match
):
    calls = 0

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        return response_or_exc

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=50, page_size=10, request_delay_seconds=0.0)
    with pytest.raises(SourceError, match=match):
        fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert calls == 1  # zero bypass retries
    source = db.get_source(SOURCE_KEY)
    assert source["cursor"] is None
    assert source["last_error"] is not None


def test_transport_timeout_raises_source_error_without_retries(db):
    calls = 0

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        raise SourceError("Wuzzuf request failed: timed out")

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=50, page_size=10, request_delay_seconds=0.0)
    with pytest.raises(SourceError, match="timed out"):
        fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert calls == 1
    assert db.get_source(SOURCE_KEY)["cursor"] is None
    assert "timed out" in (db.get_source(SOURCE_KEY)["last_error"] or "")


def test_company_lookup_network_failure_falls_back_to_none(db):
    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        if "/api/job?" in url:
            return _json_response({"data": [_job_item("job-x", company_id="comp-bad")]})
        raise SourceError("Wuzzuf request failed: connection reset")

    cfg = WuzzufSourceConfig(enabled=True, max_new_per_run=50, page_size=10, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)
    assert summary.new_posts == 1
    with db.connection() as conn:
        row = dict(conn.execute("SELECT company, content FROM posts").fetchone())
    assert row["company"] is None
    assert "Company:" not in row["content"]
