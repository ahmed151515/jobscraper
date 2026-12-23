from __future__ import annotations

import json
import re
import subprocess
import threading
import urllib.request
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

from jobscraper.hashing import post_hash
from jobscraper.models import ChannelInfo, FetchedItem
from jobscraper.web.app import _Handler


@contextmanager
def _serve(db, config):
    def factory(*args, **kwargs):
        return _Handler(*args, db=db, config=config, **kwargs)

    server = ThreadingHTTPServer(("127.0.0.1", 0), factory)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _extract_script(html: str) -> str:
    match = re.search(r"<script>(.*)</script>", html, re.DOTALL)
    assert match is not None, "served HTML missing inline <script>"
    return match.group(1)


def _render_cards_in_node(html: str, posts_payload: dict, counts_payload: dict | None = None, tab: str = "unreviewed") -> dict:
    """Execute the served inline script against a minimal fake DOM in Node.js."""
    script = _extract_script(html)
    counts = counts_payload or {
        "pending": 0,
        "unreviewed": len(posts_payload.get("posts", [])),
        "rejected": 0,
        "failed": 0,
        "reviewed": 0,
    }
    harness = r"""
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));

function makeNode(tag) {
  const node = {
    tagName: String(tag).toUpperCase(),
    className: '',
    textContent: '',
    dir: '',
    href: '',
    target: '',
    rel: '',
    hidden: false,
    disabled: false,
    dataset: {},
    attributes: {},
    childNodes: [],
    listeners: {},
    classList: {
      _set: new Set(),
      toggle(name, force) {
        if (force === undefined) {
          if (this._set.has(name)) this._set.delete(name); else this._set.add(name);
        } else if (force) {
          this._set.add(name);
        } else {
          this._set.delete(name);
        }
      },
      contains(name) { return this._set.has(name); },
    },
    append(...items) {
      for (const item of items) {
        this.childNodes.push(typeof item === 'string' ? { tagName: '#TEXT', textContent: item, childNodes: [] } : item);
      }
    },
    replaceChildren(...items) {
      this.childNodes = [];
      this.append(...items);
    },
    setAttribute(name, value) {
      this.attributes[name] = String(value);
      if (name === 'href') this.href = String(value);
      if (name === 'target') this.target = String(value);
      if (name === 'rel') this.rel = String(value);
    },
    addEventListener(type, fn) {
      this.listeners[type] = this.listeners[type] || [];
      this.listeners[type].push(fn);
    },
  };
  Object.defineProperty(node, 'innerHTML', {
    get() { throw new Error('innerHTML getter forbidden'); },
    set() { throw new Error('innerHTML setter forbidden'); },
  });
  Object.defineProperty(node, 'outerHTML', {
    get() { throw new Error('outerHTML getter forbidden'); },
    set() { throw new Error('outerHTML setter forbidden'); },
  });
  return node;
}

const byId = {};
for (const id of ['posts', 'pager', 'page-label', 'pending', 'status', 'tabs', 'prev', 'next',
                 'count-unreviewed', 'count-rejected', 'count-failed', 'count-reviewed']) {
  byId[id] = makeNode('div');
}

const tabButtons = ['unreviewed', 'rejected', 'failed', 'reviewed'].map((name) => {
  const b = makeNode('button');
  b.dataset.tab = name;
  return b;
});

const document = {
  getElementById(id) {
    if (!byId[id]) byId[id] = makeNode('div');
    return byId[id];
  },
  createElement(tag) { return makeNode(tag); },
  querySelectorAll() { return tabButtons; },
};

const fetchCalls = [];
async function fetch(url) {
  fetchCalls.push(String(url));
  if (String(url).startsWith('/api/counts')) {
    return { ok: true, status: 200, async json() { return input.counts; } };
  }
  if (String(url).startsWith('/api/posts')) {
    return { ok: true, status: 200, async json() { return input.posts; } };
  }
  throw new Error('unexpected fetch: ' + url);
}

const setInterval = () => 0;
const alert = () => {};

function serialize(node) {
  return {
    tagName: node.tagName,
    className: node.className,
    textContent: node.textContent,
    dir: node.dir,
    href: node.href,
    target: node.target,
    rel: node.rel,
    children: (node.childNodes || []).map(serialize),
  };
}

const fn = new Function('document', 'fetch', 'setInterval', 'alert', 'URL', input.script + '\nreturn { state, loadPosts, loadCounts };');
const api = fn(document, fetch, setInterval, alert, URL);

(async () => {
  await new Promise((r) => setTimeout(r, 20));
  if (input.tab !== 'unreviewed') {
    api.state.tab = input.tab;
    await api.loadPosts();
  }
  process.stdout.write(JSON.stringify({
    statusText: byId['status'].textContent,
    pendingText: byId['pending'].textContent,
    pendingHidden: byId['pending'].hidden,
    fetchCalls,
    cards: byId['posts'].childNodes.map(serialize),
  }));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    completed = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps(
            {
                "script": script,
                "posts": posts_payload,
                "counts": counts,
                "tab": tab,
            }
        ),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
    )
    return json.loads(completed.stdout)


def _find_all(node: dict, *, tag: str | None = None, class_name: str | None = None) -> list[dict]:
    found: list[dict] = []
    matches_tag = tag is None or node["tagName"] == tag.upper()
    classes = set((node.get("className") or "").split())
    matches_class = class_name is None or class_name in classes
    if matches_tag and matches_class:
        found.append(node)
    for child in node.get("children", []):
        found.extend(_find_all(child, tag=tag, class_name=class_name))
    return found


def _collect_text(node: dict) -> str:
    parts = [node.get("textContent") or ""]
    for child in node.get("children", []):
        parts.append(_collect_text(child))
    return " ".join(p for p in parts if p)


def test_api_counts_and_review(app_paths, config, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 1, "Java role", True)])
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: java",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    with _serve(db, config) as base:
        with urllib.request.urlopen(base + "/api/counts") as response:
            counts = json.loads(response.read())
        assert counts["unreviewed"] == 1

        request = urllib.request.Request(
            base + "/api/review",
            data=json.dumps({"hash": digest, "reviewed": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            assert json.loads(response.read())["ok"] is True
        with urllib.request.urlopen(base + "/api/counts") as response:
            counts = json.loads(response.read())
        assert counts["reviewed"] == 1

        undo_request = urllib.request.Request(
            base + "/api/review",
            data=json.dumps({"hash": digest, "reviewed": False}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(undo_request) as response:
            assert json.loads(response.read())["ok"] is True
        with urllib.request.urlopen(base + "/api/counts") as response:
            counts = json.loads(response.read())
        assert counts["unreviewed"] == 1


def test_api_posts_metadata_and_unified_sources(config, db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.sync_channels([ChannelInfo("a@newsletter", "Cairo Tech")])

    db.save_external_post(
        "wuzzuf",
        "wz-100",
        "Title: Backend Engineer\n\nBuild services.",
        title="Backend Engineer",
        company="Nile Labs",
        url="https://wuzzuf.net/jobs/p/100-backend-engineer",
        location="Cairo, Egypt",
        work_mode="remote",
        career_level="Experienced",
        work_type="Full Time",
        categories="IT/Software Development",
        published_at=1766346935,
        expires_at=1768938935,
        salary="40000 EGP/month",
        fetched_at=1766347000,
    )
    wz_hash = post_hash("Title: Backend Engineer\n\nBuild services.")
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", 1, "WhatsApp only role", True)],
        fetched_at=1766346990,
    )
    wa_hash = post_hash("WhatsApp only role")
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", 2, "Shared role post", True)],
        fetched_at=1766346980,
    )
    shared_hash = post_hash("Shared role post")
    db.save_external_post(
        "wuzzuf",
        "wz-shared",
        "shared role post",
        fetched_at=1766346985,
    )
    for digest in (wz_hash, wa_hash, shared_hash):
        db.update_classification(
            digest,
            status="matched",
            reason="matched: role",
            mode="keywords",
            model=None,
            filter_version=1,
            attempts=1,
        )

    with _serve(db, config) as base:
        with urllib.request.urlopen(base + "/api/posts?tab=unreviewed&page=1") as response:
            data = json.loads(response.read())

    assert data["total"] == 3
    by_hash = {post["hash"]: post for post in data["posts"]}

    wz = by_hash[wz_hash]
    assert wz["title"] == "Backend Engineer"
    assert wz["company"] == "Nile Labs"
    assert wz["url"] == "https://wuzzuf.net/jobs/p/100-backend-engineer"
    assert wz["location"] == "Cairo, Egypt"
    assert wz["work_mode"] == "remote"
    assert wz["career_level"] == "Experienced"
    assert wz["work_type"] == "Full Time"
    assert wz["categories"] == "IT/Software Development"
    assert wz["published_at"] == 1766346935
    assert wz["expires_at"] == 1768938935
    assert wz["salary"] == "40000 EGP/month"
    assert wz["channels"] == []
    assert wz["sources"] == [{"kind": "wuzzuf", "key": "wuzzuf", "name": "Wuzzuf"}]

    wa = by_hash[wa_hash]
    assert wa["channels"] == [{"jid": "a@newsletter", "name": "Cairo Tech"}]
    assert wa["sources"] == [
        {"kind": "whatsapp", "key": "a@newsletter", "name": "Cairo Tech"}
    ]
    for col in (
        "title",
        "company",
        "url",
        "location",
        "work_mode",
        "career_level",
        "work_type",
        "categories",
        "published_at",
        "expires_at",
        "salary",
    ):
        assert col in wa
        assert wa[col] is None

    shared = by_hash[shared_hash]
    assert shared["sources"] == [
        {"kind": "whatsapp", "key": "a@newsletter", "name": "Cairo Tech"},
        {"kind": "wuzzuf", "key": "wuzzuf", "name": "Wuzzuf"},
    ]


def test_web_ui_html_safety_and_pending_warning(config, db):
    with _serve(db, config) as base:
        with urllib.request.urlopen(base + "/") as response:
            html = response.read().decode("utf-8")

    assert "innerHTML" not in html
    assert "outerHTML" not in html
    assert "insertAdjacentHTML" not in html
    assert "document.write" not in html
    assert "Pending: 0" in html
    assert "Run js classify in a terminal." in html
    assert "/api/classify" not in html


def test_web_ui_renders_wuzzuf_metadata_safe_links_and_escapes_html(config, db):
    with _serve(db, config) as base:
        with urllib.request.urlopen(base + "/") as response:
            html = response.read().decode("utf-8")

    xss_title = "<script>alert(1)</script> Senior Dev"
    xss_company = "<img src=x onerror=alert(1)> EvilCo"
    posts_payload = {
        "page": 1,
        "pages": 1,
        "total": 2,
        "posts": [
            {
                "hash": "a" * 64,
                "content": "<b>raw html</b> body",
                "first_seen_at": 1766347000,
                "reviewed_at": None,
                "status": "matched",
                "reason": "matched: dev",
                "error": None,
                "title": xss_title,
                "company": xss_company,
                "url": "https://wuzzuf.net/jobs/p/safe-job",
                "location": "Cairo, Egypt",
                "work_mode": "hybrid",
                "career_level": "Experienced",
                "work_type": "Full Time",
                "categories": "IT/Software Development",
                "published_at": 1766346935,
                "expires_at": None,
                "salary": None,
                "channels": [],
                "sources": [{"kind": "wuzzuf", "key": "wuzzuf", "name": "<b>Wuzzuf</b>"}],
            },
            {
                "hash": "b" * 64,
                "content": "http link post",
                "first_seen_at": 1766347000,
                "reviewed_at": None,
                "status": "matched",
                "reason": "matched",
                "error": None,
                "title": "Minimal",
                "company": None,
                "url": "http://example.com/jobs/1",
                "location": None,
                "work_mode": None,
                "career_level": None,
                "work_type": None,
                "categories": None,
                "published_at": None,
                "expires_at": None,
                "salary": None,
                "channels": [],
                "sources": [{"kind": "wuzzuf", "key": "wuzzuf", "name": "Wuzzuf"}],
            },
        ],
    }

    rendered = _render_cards_in_node(html, posts_payload)
    assert len(rendered["cards"]) == 2

    first_card = rendered["cards"][0]
    assert _find_all(first_card, tag="script") == []
    assert _find_all(first_card, tag="img") == []
    assert _find_all(first_card, tag="b") == []

    meta_headers = _find_all(first_card, class_name="listing-meta")
    assert len(meta_headers) == 1
    meta_text = _collect_text(meta_headers[0])
    assert xss_title in meta_text
    assert xss_company in meta_text
    assert "Cairo, Egypt" in meta_text
    assert "hybrid" in meta_text
    assert "Experienced" in meta_text
    assert "Full Time" in meta_text
    assert "IT/Software Development" in meta_text
    assert "Published" in meta_text
    assert "null" not in meta_text.lower()

    # Metadata header appears above .content
    child_classes = [child.get("className", "") for child in first_card["children"]]
    assert child_classes.index("listing-meta") < child_classes.index("content")

    links = _find_all(first_card, tag="a")
    assert len(links) == 1
    assert links[0]["textContent"] == "Open listing"
    assert links[0]["href"] == "https://wuzzuf.net/jobs/p/safe-job"
    assert links[0]["target"] == "_blank"
    assert links[0]["rel"] == "noopener noreferrer"

    # Source name safely rendered as text
    source_el = _find_all(first_card, class_name="sources")[0]
    assert "<b>Wuzzuf</b>" in source_el["textContent"]
    assert "first seen" in source_el["textContent"]

    # Content safely rendered as text
    content_el = _find_all(first_card, class_name="content")[0]
    assert content_el["textContent"] == "<b>raw html</b> body"

    # Second card omits null fields and still allows http:// links
    second_card = rendered["cards"][1]
    second_meta = _find_all(second_card, class_name="listing-meta")[0]
    second_text = _collect_text(second_meta)
    assert "Minimal" in second_text
    assert "Published" not in second_text
    assert "null" not in second_text.lower()
    second_links = _find_all(second_card, tag="a")
    assert len(second_links) == 1
    assert second_links[0]["href"] == "http://example.com/jobs/1"
    assert second_links[0]["target"] == "_blank"
    assert second_links[0]["rel"] == "noopener noreferrer"


def test_web_ui_rejects_dangerous_and_relative_urls(config, db):
    with _serve(db, config) as base:
        with urllib.request.urlopen(base + "/") as response:
            html = response.read().decode("utf-8")

    bad_urls = [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "ftp://example.com/job",
        "mailto:hr@example.com",
        "//evil.example/job",
        "/jobs/relative",
        "jobs/relative",
        "https:no-slashes",
        "http://",
        "   ",
        "",
        None,
    ]
    posts_payload = {
        "page": 1,
        "pages": 1,
        "total": len(bad_urls),
        "posts": [
            {
                "hash": f"{idx:064x}",
                "content": f"post {idx}",
                "first_seen_at": 1766347000,
                "reviewed_at": None,
                "status": "matched",
                "reason": None,
                "error": None,
                "title": f"Role {idx}",
                "company": None,
                "url": bad_url,
                "location": None,
                "work_mode": None,
                "career_level": None,
                "work_type": None,
                "categories": None,
                "published_at": None,
                "expires_at": None,
                "salary": None,
                "channels": [],
                "sources": [{"kind": "wuzzuf", "key": "wuzzuf", "name": "Wuzzuf"}],
            }
            for idx, bad_url in enumerate(bad_urls)
        ],
    }

    rendered = _render_cards_in_node(html, posts_payload)
    for idx, card in enumerate(rendered["cards"]):
        assert _find_all(card, tag="a") == [], f"unexpected link for bad url {bad_urls[idx]!r}"


def test_web_ui_whatsapp_card_and_channels_fallback_and_readonly_tabs(config, db):
    with _serve(db, config) as base:
        with urllib.request.urlopen(base + "/") as response:
            html = response.read().decode("utf-8")

    posts_payload = {
        "page": 1,
        "pages": 1,
        "total": 2,
        "posts": [
            {
                "hash": "c" * 64,
                "content": "Hiring Python dev via WhatsApp",
                "first_seen_at": 1766347000,
                "reviewed_at": None,
                "status": "matched",
                "reason": "matched: python",
                "error": None,
                "title": None,
                "company": None,
                "url": None,
                "location": None,
                "work_mode": None,
                "career_level": None,
                "work_type": None,
                "categories": None,
                "published_at": None,
                "expires_at": None,
                "salary": None,
                "channels": [{"jid": "a@newsletter", "name": "Jobs WA"}],
                "sources": [{"kind": "whatsapp", "key": "a@newsletter", "name": "Jobs WA"}],
            },
            {
                "hash": "d" * 64,
                "content": "Legacy payload without sources key",
                "first_seen_at": 1766347000,
                "reviewed_at": None,
                "status": "matched",
                "reason": None,
                "error": None,
                "channels": [{"jid": "b@newsletter", "name": "Legacy WA"}],
            },
        ],
    }

    unreviewed = _render_cards_in_node(html, posts_payload, tab="unreviewed")
    card_wa, card_legacy = unreviewed["cards"]
    assert _find_all(card_wa, class_name="listing-meta") == []
    assert _find_all(card_wa, tag="a") == []
    assert "Jobs WA · first seen" in _find_all(card_wa, class_name="sources")[0]["textContent"]
    assert [b["textContent"] for b in _find_all(card_wa, tag="button")] == ["Reviewed"]

    assert "Legacy WA · first seen" in _find_all(card_legacy, class_name="sources")[0]["textContent"]

    reviewed = _render_cards_in_node(html, posts_payload, tab="reviewed")
    assert [b["textContent"] for b in _find_all(reviewed["cards"][0], tag="button")] == ["Undo"]

    for readonly_tab in ("rejected", "failed"):
        ro = _render_cards_in_node(html, posts_payload, tab=readonly_tab)
        assert _find_all(ro["cards"][0], tag="button") == []
