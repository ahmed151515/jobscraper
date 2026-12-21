"""Plain-HTTP Wuzzuf job Source adapter (stdlib only, no browser or bypass)."""

from __future__ import annotations

import calendar
import gzip
import html
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from html.parser import HTMLParser
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import WuzzufSourceConfig, wuzzuf_filter_options
from .db import Database, utc_now
from .errors import SourceError

SOURCE_KEY = "wuzzuf"
SOURCE_NAME = "Wuzzuf"
SOURCE_KIND = "wuzzuf"
JOBS_API_URL = "https://wuzzuf.net/api/job"
COMPANY_API_URL = "https://wuzzuf.net/api/company/{company_id}"
JOB_PUBLIC_URL = "https://wuzzuf.net/jobs/p/{slug}"
HTTP_TIMEOUT_SECONDS = 20.0
MAX_PAGES = 10
WATERMARK_OVERLAP_SECONDS = 300

REQUEST_HEADERS: dict[str, str] = {
    "User-Agent": "JobScraper/0.1 (+https://github.com/local/job-scraper; personal job reader)",
    "Accept": "application/vnd.api+json",
    "Accept-Encoding": "gzip",
    "Referer": "https://wuzzuf.net/",
}

_BLOCK_TAGS = frozenset(
    {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}
)
_SKIP_TAGS = frozenset({"script", "style"})
_CHALLENGE_MARKERS = (
    "<!doctype",
    "<html",
    "just a moment",
    "cf-chl",
    "cloudflare",
    "captcha",
)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True)
class WuzzufFetchSummary:
    new_posts: int = 0
    skipped_seen: int = 0
    filtered: int = 0
    fetched: int = 0
    completed: bool = False
    truncated: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "new": self.new_posts,
            "skipped_seen": self.skipped_seen,
            "filtered": self.filtered,
            "fetched": self.fetched,
            "completed": self.completed,
            "truncated": self.truncated,
        }


HttpTransport = Callable[[str, dict[str, str], float], HttpResponse]


def _last_weekday_of_month(year: int, month: int, weekday: int) -> int:
    last_day = calendar.monthrange(year, month)[1]
    last_weekday = datetime(year, month, last_day).weekday()
    return last_day - ((last_weekday - weekday) % 7)


class _EgyptFallbackTZ(tzinfo):
    """Fallback for Egypt (Africa/Cairo) when IANA tzdata is absent.

    Follows Egypt Law 24 of 2023 (UTC+2 winter, UTC+3 from last Friday of April
    00:00 EET until last Thursday of October 24:00 EEST).
    """

    def _is_dst(self, dt: datetime | None) -> bool:
        if dt is None or dt.year < 2023:
            return False
        start_day = _last_weekday_of_month(dt.year, 4, calendar.FRIDAY)
        end_day = _last_weekday_of_month(dt.year, 10, calendar.THURSDAY)
        key = (dt.month, dt.day, dt.hour)
        start = (4, start_day, 0)
        end = (10, end_day, 23)
        if key < start or key > end:
            return False
        if key == end:
            return dt.fold == 0
        return True

    def utcoffset(self, dt: datetime | None) -> timedelta:
        return timedelta(hours=3 if self._is_dst(dt) else 2)

    def dst(self, dt: datetime | None) -> timedelta:
        return timedelta(hours=1 if self._is_dst(dt) else 0)

    def tzname(self, dt: datetime | None) -> str:
        return "EEST" if self._is_dst(dt) else "EET"


def _cairo_tz() -> tzinfo:
    try:
        return ZoneInfo("Africa/Cairo")
    except ZoneInfoNotFoundError:
        return _EgyptFallbackTZ()


_CAIRO_TZ = _cairo_tz()


def parse_cairo_timestamp(value: Any) -> int | None:
    """Parse Wuzzuf timestamps (Cairo local ``MM/DD/YYYY HH:MM:SS`` or ISO-8601)."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value) if value > 0 else None
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            naive = datetime.strptime(text, fmt)
            return int(naive.replace(tzinfo=_CAIRO_TZ).timestamp())
        except ValueError:
            continue
    iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(iso_text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_CAIRO_TZ)
    return int(parsed.astimezone(timezone.utc).timestamp())


class _PlainTextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "li":
            self._parts.append("\n- ")
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def handle_entityref(self, name: str) -> None:
        if not self._skip_depth:
            self._parts.append(html.unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        if not self._skip_depth:
            self._parts.append(html.unescape(f"&#{name};"))

    def get_text(self) -> str:
        joined = html.unescape("".join(self._parts))
        lines = [" ".join(line.split()) for line in joined.splitlines()]
        collapsed: list[str] = []
        previous_blank = True
        for line in lines:
            if not line:
                if not previous_blank:
                    collapsed.append("")
                previous_blank = True
            else:
                collapsed.append(line)
                previous_blank = False
        while collapsed and not collapsed[-1]:
            collapsed.pop()
        return "\n".join(collapsed)


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    parser = _PlainTextHTMLParser()
    parser.feed(str(value))
    parser.close()
    return parser.get_text()


def _default_http_get(
    url: str, headers: dict[str, str], timeout: float
) -> HttpResponse:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return HttpResponse(
                status=int(response.status),
                headers=dict(response.headers.items()),
                body=response.read(),
            )
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        return HttpResponse(
            status=int(exc.code),
            headers=dict(exc.headers.items()) if exc.headers else {},
            body=body,
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SourceError(f"Wuzzuf request failed: {exc}") from exc


def _decode_body(response: HttpResponse) -> bytes:
    encoding = next(
        (v for k, v in response.headers.items() if k.lower() == "content-encoding"),
        "",
    ).lower()
    raw = response.body or b""
    if "gzip" in encoding or raw.startswith(b"\x1f\x8b"):
        try:
            return gzip.decompress(raw)
        except OSError as exc:
            raise SourceError(f"Wuzzuf returned invalid gzip body: {exc}") from exc
    return raw


def _get_json(
    transport: HttpTransport, url: str, *, expect_data_type: type
) -> dict[str, Any]:
    response = transport(url, dict(REQUEST_HEADERS), HTTP_TIMEOUT_SECONDS)
    if response.status in (403, 429):
        raise SourceError(f"Wuzzuf blocked or rate-limited request (HTTP {response.status})")
    if response.status != 200:
        raise SourceError(f"Wuzzuf returned HTTP {response.status}")

    content_type = next(
        (v for k, v in response.headers.items() if k.lower() == "content-type"),
        "",
    ).lower()
    raw = _decode_body(response)
    try:
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        raise SourceError(f"Wuzzuf response could not be decoded: {exc}") from exc

    stripped_lower = text.lstrip()[:300].lower()
    if "text/html" in content_type or any(
        marker in stripped_lower for marker in _CHALLENGE_MARKERS
    ):
        raise SourceError("Wuzzuf returned challenge or HTML page instead of JSON")

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SourceError(f"Wuzzuf returned malformed JSON: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(
        payload.get("data"), expect_data_type
    ):
        raise SourceError("Wuzzuf returned unexpected JSON shape")
    return payload


def _pick_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if isinstance(value, dict):
        for key in ("name", "en", "label", "slug", "key"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


def _join_names(items: Any) -> str | None:
    if not isinstance(items, list):
        return None
    names: list[str] = []
    for item in items:
        text = _pick_text(item)
        if text and text not in names:
            names.append(text)
    return ", ".join(names) if names else None


def _format_location(location: Any) -> str | None:
    if not isinstance(location, dict):
        return _pick_text(location)
    parts: list[str] = []
    for key in ("area", "city", "country"):
        text = _pick_text(location.get(key))
        if text and text not in parts:
            parts.append(text)
    return ", ".join(parts) if parts else None


def _normalize_work_mode(value: Any) -> str | None:
    text = _pick_text(value)
    if not text:
        return None
    return re.sub(r"[\s-]+", "_", text.lower())


def _extract_names_list(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    names: list[str] = []
    for item in items:
        text = _pick_text(item)
        if text and text not in names:
            names.append(text)
    return names


def _extract_country_code(location: Any) -> str | None:
    if not isinstance(location, dict):
        return None
    country = location.get("country")
    if isinstance(country, dict):
        code = country.get("code")
        if isinstance(code, str) and code.strip():
            return code.strip().upper()
    return None


def _extract_city(location: Any) -> str | None:
    if not isinstance(location, dict):
        return None
    return _pick_text(location.get("city"))


def _extract_min_experience(value: Any) -> float | None:
    if not isinstance(value, dict):
        return None
    low = value.get("min")
    if isinstance(low, (int, float)) and not isinstance(low, bool):
        return float(low)
    return None


def matches_wuzzuf_prefilters(
    attributes: dict[str, Any], config: WuzzufSourceConfig
) -> bool:
    """Return True if a raw Wuzzuf job ``attributes`` dict passes pre-filters.

    Empty lists and ``max_experience_years = None`` impose no restriction.
    Configured dimensions combine with AND; entries within a list combine with OR.
    """
    allowed_countries = {c.strip().upper() for c in config.countries if c.strip()}
    if allowed_countries:
        code = _extract_country_code(attributes.get("location"))
        if not code or code not in allowed_countries:
            return False

    allowed_cities = {c.strip().casefold() for c in config.cities if c.strip()}
    if allowed_cities:
        city = _extract_city(attributes.get("location"))
        if not city or city.casefold() not in allowed_cities:
            return False

    allowed_modes = {
        norm
        for m in config.work_modes
        if (norm := _normalize_work_mode(m)) is not None
    }
    if allowed_modes:
        mode = _normalize_work_mode(attributes.get("workplaceArrangement"))
        if not mode or mode not in allowed_modes:
            return False

    allowed_levels = {
        lv.strip().casefold() for lv in config.career_levels if lv.strip()
    }
    if allowed_levels:
        level = _pick_text(attributes.get("careerLevel"))
        if not level or level.casefold() not in allowed_levels:
            return False

    allowed_types = {
        norm
        for t in config.work_types
        if (norm := _normalize_work_mode(t)) is not None
    }
    if allowed_types:
        job_types = {
            norm
            for name in _extract_names_list(attributes.get("workTypes"))
            if (norm := _normalize_work_mode(name)) is not None
        }
        if not (job_types & allowed_types):
            return False

    allowed_roles = {r.strip().casefold() for r in config.work_roles if r.strip()}
    if allowed_roles:
        job_roles = {
            name.casefold()
            for name in _extract_names_list(attributes.get("workRoles"))
        }
        if not (job_roles & allowed_roles):
            return False

    if config.max_experience_years is not None:
        exp_min = _extract_min_experience(attributes.get("workExperienceYears"))
        if exp_min is not None and exp_min > config.max_experience_years:
            return False

    return True


def extract_observed_wuzzuf_options(
    items: Iterable[dict[str, Any]],
) -> dict[str, list[str]]:
    """Collect distinct observed filter values from raw Wuzzuf job API items."""
    countries: dict[str, str] = {}
    cities: dict[str, str] = {}
    work_modes: dict[str, str] = {}
    career_levels: dict[str, str] = {}
    work_types: dict[str, str] = {}
    work_roles: dict[str, str] = {}

    def _add(bucket: dict[str, str], value: str | None) -> None:
        if value:
            cleaned = value.strip()
            if cleaned:
                bucket.setdefault(cleaned.casefold(), cleaned)

    for item in items:
        if not isinstance(item, dict):
            continue
        attrs = item.get("attributes")
        if not isinstance(attrs, dict):
            continue
        location = attrs.get("location")
        _add(countries, _extract_country_code(location))
        _add(cities, _extract_city(location))
        _add(work_modes, _normalize_work_mode(attrs.get("workplaceArrangement")))
        _add(career_levels, _pick_text(attrs.get("careerLevel")))
        for name in _extract_names_list(attrs.get("workTypes")):
            _add(work_types, _normalize_work_mode(name))
        for name in _extract_names_list(attrs.get("workRoles")):
            _add(work_roles, name)

    return {
        "countries": sorted(countries.values(), key=str.casefold),
        "cities": sorted(cities.values(), key=str.casefold),
        "work_modes": sorted(work_modes.values(), key=str.casefold),
        "career_levels": sorted(career_levels.values(), key=str.casefold),
        "work_types": sorted(work_types.values(), key=str.casefold),
        "work_roles": sorted(work_roles.values(), key=str.casefold),
    }


def get_wuzzuf_filter_options(
    db: Database | None = None,
    *,
    items: Iterable[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return GUI-ready Wuzzuf filter metadata enriched with observed values."""
    combined: dict[str, list[str]] = {}
    sources: list[dict[str, list[str]]] = []
    if db is not None:
        sources.append(db.observed_source_values(SOURCE_KEY))
    if items is not None:
        sources.append(extract_observed_wuzzuf_options(items))
    for source_dict in sources:
        for key, values in source_dict.items():
            combined.setdefault(key, []).extend(values)
    return wuzzuf_filter_options(observed=combined)


def _format_experience(value: Any) -> str | None:
    if not isinstance(value, dict):
        return _pick_text(value)
    low = value.get("min")
    high = value.get("max")
    low_int = int(low) if isinstance(low, (int, float)) and not isinstance(low, bool) else None
    high_int = int(high) if isinstance(high, (int, float)) and not isinstance(high, bool) else None
    if low_int is not None and high_int is not None:
        return f"{low_int} years" if low_int == high_int else f"{low_int}-{high_int} years"
    if low_int is not None:
        return f"{low_int}+ years"
    if high_int is not None:
        return f"Up to {high_int} years"
    return None


def _format_salary(salary: Any, *, hidden: bool) -> str | None:
    if hidden or not isinstance(salary, dict):
        return None
    low = salary.get("min")
    high = salary.get("max")
    currency = _pick_text(salary.get("currency")) or ""
    period = _pick_text(salary.get("period")) or ""
    details = _pick_text(salary.get("additionalDetails")) or ""

    has_low = isinstance(low, (int, float)) and not isinstance(low, bool)
    has_high = isinstance(high, (int, float)) and not isinstance(high, bool)
    amount = ""
    if has_low and has_high:
        amount = f"{int(low)}" if low == high else f"{int(low)}-{int(high)}"
    elif has_low:
        amount = f"From {int(low)}"
    elif has_high:
        amount = f"Up to {int(high)}"

    parts: list[str] = []
    if amount:
        parts.append(amount)
    if currency:
        parts.append(currency)
    base = " ".join(parts)
    if base and period:
        base = f"{base}/{period}"
    if base and details:
        base = f"{base} ({details})"
    elif not base and details:
        base = details
    return base or None


def _canonical_url(attributes: dict[str, Any]) -> str | None:
    slug = _pick_text(attributes.get("slug"))
    if slug:
        return JOB_PUBLIC_URL.format(slug=slug.lstrip("/"))
    uri = _pick_text(attributes.get("uri"))
    if uri and uri.startswith(("http://", "https://")):
        return uri
    return None


def _build_content(
    *,
    title: str | None,
    company: str | None,
    location: str | None,
    work_mode: str | None,
    career_level: str | None,
    experience: str | None,
    work_type: str | None,
    categories: str | None,
    salary: str | None,
    description: str,
    requirements: str,
) -> str:
    header_fields = (
        ("Title", title),
        ("Company", company),
        ("Location", location),
        ("Work mode", work_mode),
        ("Career level", career_level),
        ("Experience", experience),
        ("Work type", work_type),
        ("Categories", categories),
        ("Salary", salary),
    )
    header = [f"{label}: {value}" for label, value in header_fields if value]
    sections: list[str] = []
    if header:
        sections.append("\n".join(header))
    if description:
        sections.append(description)
    if requirements:
        sections.append(f"Requirements:\n{requirements}")
    return "\n\n".join(sections).strip()


def _extract_company_id(item: dict[str, Any]) -> str | None:
    relationships = item.get("relationships")
    if not isinstance(relationships, dict):
        return None
    company = relationships.get("company")
    if not isinstance(company, dict):
        return None
    data = company.get("data")
    if not isinstance(data, dict):
        return None
    return _pick_text(data.get("id"))


def _resolve_company(
    company_id: str | None,
    *,
    hidden: bool,
    cache: dict[str, str | None],
    transport: HttpTransport,
    delay_seconds: float,
    sleep: Callable[[float], None],
) -> str | None:
    if hidden or not company_id:
        return None
    if company_id in cache:
        return cache[company_id]
    if delay_seconds > 0:
        sleep(delay_seconds)
    url = COMPANY_API_URL.format(company_id=company_id)
    try:
        payload = _get_json(transport, url, expect_data_type=dict)
    except SourceError:
        cache[company_id] = None
        return None
    attributes = payload["data"].get("attributes")
    name = _pick_text(attributes.get("name")) if isinstance(attributes, dict) else None
    cache[company_id] = name
    return name


def _parse_cursor(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    return int(text) if text.isdigit() else None


def fetch_wuzzuf(
    db: Database,
    config: WuzzufSourceConfig,
    *,
    transport: HttpTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> WuzzufFetchSummary:
    """Fetch active newest-first Wuzzuf jobs incrementally into ``db``.

    Configured pre-filters run on unseen active listings before company lookups,
    DB insertion, and Classification. To re-scan recent listings after editing
    pre-filters, clear the watermark cursor:
    ``UPDATE sources SET cursor = NULL WHERE source_key = 'wuzzuf';``.
    """
    http_get = transport or _default_http_get
    db.upsert_source(SOURCE_KEY, name=SOURCE_NAME, kind=SOURCE_KIND)
    source = db.get_source(SOURCE_KEY) or {}
    existing_cursor = _parse_cursor(source.get("cursor"))
    cutoff = (
        existing_cursor - WATERMARK_OVERLAP_SECONDS
        if existing_cursor is not None
        else None
    )

    delay = max(0.0, float(config.request_delay_seconds))
    page_size = int(config.page_size)
    max_new = int(config.max_new_per_run)
    company_cache: dict[str, str | None] = {}

    offset = 0
    fetched = 0
    new_posts = 0
    skipped_seen = 0
    filtered = 0
    newest_posted_at: int | None = None
    completed = False
    truncated = False
    now = utc_now()

    try:
        for page_index in range(MAX_PAGES):
            if page_index > 0 and delay > 0:
                sleep(delay)
            url = (
                f"{JOBS_API_URL}?page[limit]={page_size}"
                f"&page[offset]={offset}&sort=-postedAt"
            )
            payload = _get_json(http_get, url, expect_data_type=list)
            items = payload["data"]
            fetched += len(items)
            if not items:
                completed = True
                break

            active_items = [
                item
                for item in items
                if isinstance(item, dict)
                and isinstance(item.get("attributes"), dict)
                and str(item["attributes"].get("status") or "").lower() == "active"
                and item.get("id") is not None
            ]
            candidate_ids = [str(item["id"]) for item in active_items]
            seen_ids = db.existing_external_ids(SOURCE_KEY, candidate_ids)

            unseen_active = 0
            reached_watermark = False
            for item in active_items:
                external_id = str(item["id"])
                attrs = item["attributes"]
                published_at = parse_cairo_timestamp(attrs.get("postedAt"))
                if published_at is not None:
                    newest_posted_at = (
                        published_at
                        if newest_posted_at is None
                        else max(newest_posted_at, published_at)
                    )
                if cutoff is not None and published_at is not None and published_at < cutoff:
                    reached_watermark = True
                    break
                if external_id in seen_ids:
                    skipped_seen += 1
                    continue
                unseen_active += 1
                if new_posts >= max_new:
                    truncated = True
                    break
                if not matches_wuzzuf_prefilters(attrs, config):
                    filtered += 1
                    continue

                hide_company = bool(attrs.get("hideCompany", False))
                company = _resolve_company(
                    _extract_company_id(item),
                    hidden=hide_company,
                    cache=company_cache,
                    transport=http_get,
                    delay_seconds=delay,
                    sleep=sleep,
                )
                title = _pick_text(attrs.get("title"))
                location = _format_location(attrs.get("location"))
                work_mode = _normalize_work_mode(attrs.get("workplaceArrangement"))
                career_level = _pick_text(attrs.get("careerLevel"))
                experience = _format_experience(attrs.get("workExperienceYears"))
                work_type = _join_names(attrs.get("workTypes"))
                categories = _join_names(attrs.get("workRoles"))
                hide_salary = bool(attrs.get("hideSalary", False))
                salary = _format_salary(attrs.get("salary"), hidden=hide_salary)
                url_value = _canonical_url(attrs)
                expires_at = parse_cairo_timestamp(attrs.get("expireAt"))
                description = strip_html(attrs.get("description"))
                requirements = strip_html(attrs.get("requirements"))
                content = _build_content(
                    title=title,
                    company=company,
                    location=location,
                    work_mode=work_mode,
                    career_level=career_level,
                    experience=experience,
                    work_type=work_type,
                    categories=categories,
                    salary=salary,
                    description=description,
                    requirements=requirements,
                )
                if not content:
                    seen_ids.add(external_id)
                    continue

                created = db.save_external_post(
                    SOURCE_KEY,
                    external_id,
                    content,
                    title=title,
                    company=company,
                    url=url_value,
                    location=location,
                    work_mode=work_mode,
                    career_level=career_level,
                    work_type=work_type,
                    categories=categories,
                    published_at=published_at,
                    expires_at=expires_at,
                    salary=salary,
                    fetched_at=now,
                )
                seen_ids.add(external_id)
                if created:
                    new_posts += 1

            if truncated:
                break
            if reached_watermark:
                completed = True
                break
            if len(items) < page_size:
                completed = True
                break
            if active_items and unseen_active == 0:
                completed = True
                break
            offset += len(items)
        else:
            truncated = True
    except SourceError as exc:
        db.update_source_state(
            SOURCE_KEY,
            last_error=str(exc)[:1000],
            updated_at=now,
        )
        raise

    next_cursor: str | None = None
    if completed and not truncated and newest_posted_at is not None:
        if existing_cursor is None or newest_posted_at > existing_cursor:
            next_cursor = str(newest_posted_at)
        else:
            next_cursor = str(existing_cursor)

    if next_cursor is not None:
        db.update_source_state(
            SOURCE_KEY,
            last_fetched_at=now,
            last_error=None,
            cursor=next_cursor,
            updated_at=now,
        )
    else:
        db.update_source_state(
            SOURCE_KEY,
            last_fetched_at=now,
            last_error=None,
            updated_at=now,
        )

    return WuzzufFetchSummary(
        new_posts=new_posts,
        skipped_seen=skipped_seen,
        filtered=filtered,
        fetched=fetched,
        completed=completed,
        truncated=truncated,
    )
