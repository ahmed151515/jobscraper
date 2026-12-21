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
    extract_observed_wuzzuf_options,
    fetch_wuzzuf,
    get_wuzzuf_filter_options,
    matches_wuzzuf_prefilters,
    parse_cairo_timestamp,
    strip_html,
)


def _workplace_payload(workplace: str) -> dict | str:
    """Build the live Wuzzuf API workplaceArrangement object shape."""
    known = {
        "on_site": ("On-site", "في المقر", "a/On-Site-Jobs-in-Egypt"),
        "hybrid": ("Hybrid", "هجين", "a/Hybrid-Jobs-in-Egypt"),
        "remote": ("Remote", "عن بُعد", "a/Remote-Jobs-in-Egypt"),
    }
    key = workplace.strip().lower().replace("-", "_").replace(" ", "_")
    if key in known:
        displayed, arabic, browse_page = known[key]
        return {
            "id": {"on_site": 1, "hybrid": 2, "remote": 3}[key],
            "displayedName": displayed,
            "translations": {"displayed_name": {"ar": arabic, "en": key}},
            "browsePage": browse_page,
        }
    return {"displayedName": workplace}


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
            "workplaceArrangement": _workplace_payload(workplace),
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


def test_prefilters_empty_allow_all_tech_and_nontech(db):
    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        if "/api/job?" in url:
            return _json_response(
                {
                    "data": [
                        _job_item(
                            "eg-tech",
                            company_id=None,
                            country_code="EG",
                            work_roles=[{"name": "IT/Software Development"}],
                        ),
                        _job_item(
                            "sa-sales",
                            company_id=None,
                            country_code="SA",
                            country_name="Saudi Arabia",
                            city="Riyadh",
                            exp_min=10,
                            workplace="on_site",
                            career_level="Manager",
                            work_types=[{"name": "Part Time"}],
                            work_roles=[{"name": "Sales/Retail"}],
                        ),
                    ]
                }
            )
        raise AssertionError(f"Unexpected URL: {url}")

    cfg = WuzzufSourceConfig(enabled=True, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)
    assert summary.new_posts == 2
    assert summary.filtered_out == 0
    summary_dict = summary.as_dict()
    assert summary_dict["filtered_out"] == 0
    assert "filtered" not in summary_dict
    assert db.existing_external_ids(SOURCE_KEY) == {"eg-tech", "sa-sales"}


@pytest.mark.parametrize(
    "cfg_kwargs,item_kwargs,expected",
    [
        # countries (case-insensitive ISO code, missing dropped)
        ({"countries": ["EG"]}, {"country_code": "EG"}, True),
        ({"countries": ["eg"]}, {"country_code": "EG"}, True),
        ({"countries": ["EG"]}, {"country_code": "SA"}, False),
        ({"countries": ["EG"]}, {"country_code": ""}, False),
        # cities (case-insensitive, missing dropped)
        ({"cities": ["cairo", "GIZA"]}, {"city": "Cairo"}, True),
        ({"cities": ["cairo", "GIZA"]}, {"city": "giza"}, True),
        ({"cities": ["Cairo"]}, {"city": "Alexandria"}, False),
        ({"cities": ["Cairo"]}, {"city": ""}, False),
        # work_modes (normalized)
        ({"work_modes": ["remote", "hybrid"]}, {"workplace": "Hybrid"}, True),
        ({"work_modes": ["on_site"]}, {"workplace": "On-site"}, True),
        ({"work_modes": ["remote"]}, {"workplace": "on_site"}, False),
        ({"work_modes": ["remote"]}, {"workplace": ""}, False),
        # career_levels (case-insensitive)
        ({"career_levels": ["entry level", "Experienced"]}, {"career_level": "Entry Level"}, True),
        ({"career_levels": ["Entry Level"]}, {"career_level": "Manager"}, False),
        ({"career_levels": ["Entry Level"]}, {"career_level": ""}, False),
        # work_types (snake_case matches Wuzzuf title case, OR across multi-value)
        ({"work_types": ["full_time"]}, {"work_types": [{"name": "Full Time"}]}, True),
        ({"work_types": ["internship"]}, {"work_types": [{"name": "Full Time"}, {"name": "Internship"}]}, True),
        ({"work_types": ["freelance"]}, {"work_types": [{"name": "Full Time"}]}, False),
        ({"work_types": ["full_time"]}, {"work_types": []}, False),
        # work_roles (case-insensitive, OR across multi-value)
        ({"work_roles": ["it/software development"]}, {"work_roles": [{"name": "IT/Software Development"}]}, True),
        ({"work_roles": ["Sales/Retail"]}, {"work_roles": [{"name": "Marketing/PR"}, {"name": "Sales/Retail"}]}, True),
        ({"work_roles": ["Accounting/Finance"]}, {"work_roles": [{"name": "IT/Software Development"}]}, False),
        ({"work_roles": ["Accounting/Finance"]}, {"work_roles": []}, False),
        # max_experience_years boundary handling (min <= max passes; min is None passes)
        ({"max_experience_years": 3}, {"exp_min": 2, "exp_max": 5}, True),
        ({"max_experience_years": 3}, {"exp_min": 3, "exp_max": 6}, True),
        ({"max_experience_years": 3}, {"exp_min": 4, "exp_max": 6}, False),
        ({"max_experience_years": 3}, {"exp_min": None, "exp_max": 5}, True),
        ({"max_experience_years": 0}, {"exp_min": 0, "exp_max": 1}, True),
        ({"max_experience_years": 0}, {"exp_min": 1, "exp_max": 3}, False),
        ({"max_experience_years": 0}, {"exp_min": None, "exp_max": None}, True),
        # Combined AND across dimensions
        (
            {
                "countries": ["EG"],
                "cities": ["Cairo", "Giza"],
                "work_modes": ["hybrid", "remote"],
                "career_levels": ["Experienced"],
                "work_types": ["full_time"],
                "work_roles": ["IT/Software Development"],
                "max_experience_years": 5,
            },
            {
                "country_code": "EG",
                "city": "Giza",
                "workplace": "remote",
                "career_level": "Experienced",
                "work_types": [{"name": "Full Time"}],
                "work_roles": [{"name": "IT/Software Development"}],
                "exp_min": 4,
            },
            True,
        ),
        (
            {
                "countries": ["EG"],
                "cities": ["Cairo"],
                "max_experience_years": 5,
            },
            {
                "country_code": "EG",
                "city": "Cairo",
                "exp_min": 6,
            },
            False,
        ),
    ],
)
def test_matches_wuzzuf_prefilters(cfg_kwargs, item_kwargs, expected):
    cfg = WuzzufSourceConfig(**cfg_kwargs)
    attrs = _job_item("job-test", **item_kwargs)["attributes"]
    assert matches_wuzzuf_prefilters(attrs, cfg) is expected


def test_prefilters_drop_before_company_lookup_and_db_insert_and_advance_cursor(db):
    calls: list[str] = []

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        calls.append(url)
        if "/api/job?" in url:
            return _json_response(
                {
                    "data": [
                        # Dropped by country -> must NOT call /api/company/comp-sa
                        _job_item(
                            "sa-1",
                            company_id="comp-sa",
                            country_code="SA",
                            posted_at="12/21/2026 22:00:00",
                        ),
                        # Dropped by exp_min -> must NOT call /api/company/comp-senior
                        _job_item(
                            "eg-senior",
                            company_id="comp-senior",
                            country_code="EG",
                            exp_min=7,
                            posted_at="12/21/2026 21:58:00",
                        ),
                        # Passes -> MUST call /api/company/comp-ok and save
                        _job_item(
                            "eg-ok",
                            company_id="comp-ok",
                            country_code="EG",
                            city="cairo",
                            exp_min=3,
                            posted_at="12/21/2026 21:55:00",
                        ),
                    ]
                }
            )
        if url.endswith("/api/company/comp-ok"):
            return _json_response({"data": {"id": "comp-ok", "attributes": {"name": "Cairo Tech"}}})
        raise AssertionError(f"Unexpected company lookup: {url}")

    cfg = WuzzufSourceConfig(
        enabled=True,
        countries=["EG"],
        cities=["Cairo"],
        max_experience_years=3,
        page_size=10,
        request_delay_seconds=0.0,
    )
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert summary.new_posts == 1
    assert summary.filtered_out == 2
    assert summary.fetched == 3
    assert summary.completed is True
    assert summary.truncated is False

    company_calls = [u for u in calls if "/api/company/" in u]
    assert company_calls == ["https://wuzzuf.net/api/company/comp-ok"]
    assert db.existing_external_ids(SOURCE_KEY) == {"eg-ok"}
    assert db.counts().pending == 1
    # Cursor advances past the newest fetched postedAt (22:00:00 Cairo -> 20:00:00 UTC),
    # even though sa-1 was pre-filtered out.
    assert db.get_source(SOURCE_KEY)["cursor"] == str(_utc_epoch(2026, 12, 21, 20, 0, 0))


def test_prefilters_all_filtered_page_still_advances_cursor_on_clean_sweep(db):
    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        if "/api/job?" in url:
            return _json_response(
                {
                    "data": [
                        _job_item(
                            "us-1",
                            company_id="comp-never",
                            country_code="US",
                            posted_at="12/21/2026 22:05:00",
                        ),
                    ]
                }
            )
        raise AssertionError(f"Should never look up company: {url}")

    cfg = WuzzufSourceConfig(
        enabled=True,
        countries=["EG"],
        page_size=10,
        request_delay_seconds=0.0,
    )
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)

    assert summary.new_posts == 0
    assert summary.filtered_out == 1
    assert summary.completed is True
    assert db.counts().pending == 0
    assert db.get_source(SOURCE_KEY)["cursor"] == str(_utc_epoch(2026, 12, 21, 20, 5, 0))


def test_prefilters_errored_or_truncated_sweep_does_not_advance_cursor(db):
    # Case 1: page 0 has filtered item, page 1 fails with HTTP 403 -> cursor stays None
    def fail_page_2(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        if "page[offset]=0" in url:
            return _json_response(
                {
                    "data": [
                        _job_item(f"us-{i}", company_id=None, country_code="US", posted_at="12/21/2026 22:10:00")
                        for i in range(10)
                    ]
                }
            )
        return HttpResponse(status=403, headers={}, body=b"Forbidden")

    cfg = WuzzufSourceConfig(
        enabled=True,
        countries=["EG"],
        page_size=10,
        max_new_per_run=50,
        request_delay_seconds=0.0,
    )
    with pytest.raises(SourceError, match="403"):
        fetch_wuzzuf(db, cfg, transport=fail_page_2, sleep=lambda _s: None)
    assert db.get_source(SOURCE_KEY)["cursor"] is None

    # Case 2: truncated by max_new_per_run after filtering -> cursor stays None
    def mixed_pages(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        return _json_response(
            {
                "data": [
                    _job_item("sa-skip", company_id=None, country_code="SA", posted_at="12/21/2026 22:20:00"),
                    _job_item("eg-1", company_id=None, country_code="EG", posted_at="12/21/2026 22:19:00"),
                    _job_item("eg-2", company_id=None, country_code="EG", posted_at="12/21/2026 22:18:00"),
                ]
            }
        )

    cfg_cap = WuzzufSourceConfig(
        enabled=True,
        countries=["EG"],
        page_size=10,
        max_new_per_run=1,
        request_delay_seconds=0.0,
    )
    summary = fetch_wuzzuf(db, cfg_cap, transport=mixed_pages, sleep=lambda _s: None)
    assert summary.new_posts == 1
    assert summary.filtered_out == 1
    assert summary.truncated is True
    assert db.get_source(SOURCE_KEY)["cursor"] is None


def test_prefilters_max_pages_truncation_does_not_advance_cursor(db):
    calls = 0

    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        offset = int(url.split("page[offset]=")[1].split("&")[0])
        return _json_response(
            {
                "data": [
                    _job_item(
                        f"us-{offset + i}",
                        company_id=None,
                        country_code="US",
                        posted_at="12/21/2026 22:30:00",
                    )
                    for i in range(10)
                ]
            }
        )

    cfg = WuzzufSourceConfig(
        enabled=True,
        countries=["EG"],
        page_size=10,
        max_new_per_run=100,
        request_delay_seconds=0.0,
    )
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)
    assert calls == MAX_PAGES
    assert summary.new_posts == 0
    assert summary.filtered_out == MAX_PAGES * 10
    assert summary.truncated is True
    assert db.get_source(SOURCE_KEY)["cursor"] is None


def test_extract_observed_and_get_wuzzuf_filter_options(db):
    db.upsert_source(SOURCE_KEY, name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.save_external_post(
        SOURCE_KEY,
        "db-1",
        "Stored job",
        location="Maadi, Cairo, Egypt",
        work_mode="hybrid",
        career_level="Experienced",
        work_type="Full Time",
        categories="Accounting/Finance",
    )
    raw_items = [
        _job_item(
            "api-1",
            country_code="AE",
            city="Dubai",
            workplace="remote",
            career_level="Manager",
            work_types=[{"name": "Contract"}],
            work_roles=[{"name": "Engineering - Telecom/Technology"}],
        )
    ]

    observed = extract_observed_wuzzuf_options(raw_items)
    assert observed["countries"] == ["AE"]
    assert observed["cities"] == ["Dubai"]
    assert observed["work_modes"] == ["remote"]
    assert observed["career_levels"] == ["Manager"]
    assert observed["work_types"] == ["contract"]
    assert observed["work_roles"] == ["Engineering - Telecom/Technology"]

    gui_options = get_wuzzuf_filter_options(db=db, items=raw_items)
    assert [o["value"] for o in gui_options["cities"]["options"]] == ["Cairo", "Dubai"]
    assert [o["value"] for o in gui_options["work_roles"]["options"]] == [
        "Accounting/Finance",
        "Engineering - Telecom/Technology",
    ]
    assert "contract" in [o["value"] for o in gui_options["work_types"]["options"]]
    assert "EG" in [o["value"] for o in gui_options["countries"]["options"]]
    assert "AE" in [o["value"] for o in gui_options["countries"]["options"]]


@pytest.mark.parametrize(
    "payload,expected",
    [
        (
            {
                "id": 1,
                "displayedName": "On-site",
                "translations": {"displayed_name": {"ar": "في المقر", "en": "on_site"}},
                "browsePage": "a/On-Site-Jobs-in-Egypt",
            },
            "on_site",
        ),
        (
            {
                "id": 2,
                "displayedName": "Hybrid",
                "translations": {"displayed_name": {"ar": "هجين", "en": "hybrid"}},
                "browsePage": "a/Hybrid-Jobs-in-Egypt",
            },
            "hybrid",
        ),
        (
            {
                "id": 3,
                "displayedName": "Remote",
                "translations": {"displayed_name": {"ar": "عن بُعد", "en": "remote"}},
                "browsePage": "a/Remote-Jobs-in-Egypt",
            },
            "remote",
        ),
        ({"displayedName": "On-site"}, "on_site"),
        ({"displayedName": "Hybrid"}, "hybrid"),
        ({"displayedName": "Remote"}, "remote"),
    ],
)
def test_fetch_wuzzuf_parses_live_workplace_arrangement_shapes(db, payload, expected):
    def transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        if "/api/job?" in url:
            item = _job_item("live-wm", company_id=None)
            item["attributes"]["workplaceArrangement"] = payload
            return _json_response({"data": [item]})
        raise AssertionError(f"Unexpected URL: {url}")

    cfg = WuzzufSourceConfig(enabled=True, request_delay_seconds=0.0)
    summary = fetch_wuzzuf(db, cfg, transport=transport, sleep=lambda _s: None)
    assert summary.new_posts == 1
    with db.connection() as conn:
        row = conn.execute("SELECT work_mode FROM posts").fetchone()
    assert row["work_mode"] == expected
