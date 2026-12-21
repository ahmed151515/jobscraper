"""Local review web UI. No WhatsApp, classifier, subprocess, or locks."""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ..config import Config
from ..db import Database
from ..paths import AppPaths

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def _html(pending: int) -> str:
    return r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job Scraper</title>
<style>
:root { color-scheme: light dark; --bg:#f7f7f5; --card:#fff; --ink:#1d1d1f; --muted:#68686d; --line:#deded9; --accent:#1f6f5c; --warn:#8a5a00; }
@media (prefers-color-scheme: dark) { :root { --bg:#171816; --card:#20211e; --ink:#ecece7; --muted:#a4a49c; --line:#383a35; --accent:#77c7ae; --warn:#e0b25c; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 860px; margin: 0 auto; padding: 24px 18px 60px; }
header { display:flex; gap:16px; align-items:baseline; flex-wrap:wrap; margin-bottom:18px; }
h1 { font-size:1.5rem; margin:0; letter-spacing:-.02em; }
.muted { color:var(--muted); font-size:.9rem; }
.pending { border:1px solid var(--line); background:var(--card); padding:10px 12px; border-radius:10px; margin:12px 0; color:var(--warn); }
.pending[hidden] { display:none; }
nav { display:flex; gap:6px; flex-wrap:wrap; border-bottom:1px solid var(--line); margin-bottom:18px; }
button { font:inherit; cursor:pointer; border:1px solid var(--line); background:var(--card); color:var(--ink); padding:8px 12px; border-radius:8px; }
button:hover { border-color:var(--accent); }
nav button { border:0; border-bottom:2px solid transparent; border-radius:0; background:transparent; padding:10px 12px; color:var(--muted); }
nav button.active { color:var(--ink); border-bottom-color:var(--accent); font-weight:600; }
.count { display:inline-block; min-width:1.4em; text-align:center; background:var(--bg); border-radius:999px; padding:0 6px; font-size:.8em; margin-left:4px; }
article { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:12px; }
article .top { display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }
article .sources { color:var(--muted); font-size:.85rem; }
article .listing-meta { margin-top:10px; padding-bottom:10px; border-bottom:1px solid var(--line); display:flex; flex-direction:column; gap:4px; }
article .listing-head { display:flex; justify-content:space-between; align-items:baseline; gap:10px; flex-wrap:wrap; }
article .listing-title { font-weight:600; font-size:1.05rem; overflow-wrap:anywhere; }
article .listing-link { color:var(--accent); font-size:.9rem; font-weight:600; text-decoration:none; white-space:nowrap; }
article .listing-link:hover { text-decoration:underline; }
article .listing-fields { color:var(--muted); font-size:.85rem; overflow-wrap:anywhere; display:flex; flex-wrap:wrap; gap:4px 10px; }
article .content { margin:12px 0; white-space:pre-wrap; overflow-wrap:anywhere; }
article .reason { color:var(--muted); font-size:.9rem; border-top:1px solid var(--line); padding-top:10px; }
article .actions { margin-top:12px; display:flex; justify-content:flex-end; }
.empty { color:var(--muted); text-align:center; padding:40px 0; }
.error { color:#b33; }
.pager { display:flex; gap:10px; justify-content:center; align-items:center; margin-top:20px; }
footer { margin-top:32px; color:var(--muted); font-size:.8rem; }
@media (max-width:600px) { article .top { flex-direction:column; } }
</style>
</head>
<body>
<main>
<header>
  <h1>Job Scraper</h1>
  <span class="muted" id="status">__PENDING_LABEL__</span>
</header>
<div class="pending" id="pending" hidden></div>
<nav id="tabs">
  <button data-tab="unreviewed" class="active">Unreviewed <span class="count" id="count-unreviewed">0</span></button>
  <button data-tab="rejected">Rejected <span class="count" id="count-rejected">0</span></button>
  <button data-tab="failed">Failed <span class="count" id="count-failed">0</span></button>
  <button data-tab="reviewed">Reviewed <span class="count" id="count-reviewed">0</span></button>
</nav>
<section id="posts" aria-live="polite"></section>
<div class="pager" id="pager" hidden>
  <button id="prev" type="button">Newer</button>
  <span class="muted" id="page-label"></span>
  <button id="next" type="button">Older</button>
</div>
<footer>Local only. Press Ctrl+C in the terminal to stop.</footer>
</main>
<script>
const state = { tab: 'unreviewed', page: 1 };
const posts = document.getElementById('posts');
const pager = document.getElementById('pager');
const pageLabel = document.getElementById('page-label');
const pending = document.getElementById('pending');
const statusEl = document.getElementById('status');

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function safeExternalUrl(value) {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  if (!trimmed || !/^https?:\/\//i.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    if (!parsed.hostname) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

function nonEmptyText(value) {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function buildListingMeta(post) {
  const title = nonEmptyText(post.title);
  const safeHref = safeExternalUrl(post.url);
  const fields = [];
  for (const value of [
    post.company,
    post.location,
    post.work_mode,
    post.career_level,
    post.work_type,
    post.categories,
    post.salary,
  ]) {
    const text = nonEmptyText(value);
    if (text) fields.push(text);
  }
  if (typeof post.published_at === 'number' && Number.isFinite(post.published_at)) {
    fields.push('Published ' + new Date(post.published_at * 1000).toLocaleDateString());
  }
  if (!title && !safeHref && !fields.length) return null;

  const box = el('div', '', 'listing-meta');
  if (title || safeHref) {
    const head = el('div', '', 'listing-head');
    if (title) {
      const titleEl = el('div', title, 'listing-title');
      titleEl.dir = 'auto';
      head.append(titleEl);
    }
    if (safeHref) {
      const link = el('a', 'Open listing', 'listing-link');
      link.href = safeHref;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      head.append(link);
    }
    box.append(head);
  }
  if (fields.length) {
    const fieldRow = el('div', '', 'listing-fields');
    fieldRow.dir = 'auto';
    for (const field of fields) {
      fieldRow.append(el('span', field));
    }
    box.append(fieldRow);
  }
  return box;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || ('HTTP ' + response.status));
  return data;
}

async function loadCounts() {
  const counts = await api('/api/counts');
  for (const key of ['unreviewed','rejected','failed','reviewed']) {
    document.getElementById('count-' + key).textContent = counts[key] ?? 0;
  }
  const n = counts.pending ?? 0;
  pending.hidden = n === 0;
  pending.textContent = n + ' Posts are waiting for classification. Run js classify in a terminal.';
  statusEl.textContent = 'Pending: ' + n;
}

async function loadPosts() {
  statusEl.textContent = 'Loading...';
  try {
    const data = await api('/api/posts?tab=' + encodeURIComponent(state.tab) + '&page=' + state.page);
    posts.replaceChildren();
    if (!data.posts.length) {
      posts.append(el('div', 'No Posts in this tab.', 'empty'));
    }
    for (const post of data.posts) {
      const card = document.createElement('article');
      const top = el('div', '', 'top');
      const meta = el('div', '', 'sources');
      const sourceList = Array.isArray(post.sources) && post.sources.length
        ? post.sources
        : (Array.isArray(post.channels) ? post.channels : []);
      const names = sourceList.map(s => s && s.name).filter(Boolean).join(' · ');
      meta.textContent = (names || 'Unknown Source') + ' · first seen ' + new Date(post.first_seen_at * 1000).toLocaleString();
      top.append(meta);

      const listingMeta = buildListingMeta(post);
      const content = el('div', post.content, 'content');
      content.dir = 'auto';
      card.append(top);
      if (listingMeta) card.append(listingMeta);
      card.append(content);

      if (post.reason) card.append(el('div', post.reason, 'reason'));
      if (post.error) card.append(el('div', post.error, 'reason error'));

      const actions = el('div', '', 'actions');
      if (state.tab === 'unreviewed') {
        const button = el('button', 'Reviewed');
        button.addEventListener('click', () => review(post.hash, true));
        actions.append(button);
      } else if (state.tab === 'reviewed') {
        const button = el('button', 'Undo');
        button.addEventListener('click', () => review(post.hash, false));
        actions.append(button);
      }
      if (actions.childNodes.length) card.append(actions);
      posts.append(card);
    }
    pager.hidden = data.pages <= 1;
    pageLabel.textContent = 'Page ' + data.page + ' of ' + data.pages + ' · ' + data.total + ' Posts';
    document.getElementById('prev').disabled = data.page <= 1;
    document.getElementById('next').disabled = data.page >= data.pages;
  } catch (err) {
    posts.replaceChildren(el('div', err.message, 'empty error'));
    statusEl.textContent = 'Error';
  }
}

async function review(hash, reviewed) {
  try {
    await api('/api/review', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hash, reviewed })
    });
    await Promise.all([loadCounts(), loadPosts()]);
  } catch (err) {
    alert(err.message);
  }
}

document.getElementById('tabs').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-tab]');
  if (!button) return;
  state.tab = button.dataset.tab;
  state.page = 1;
  for (const item of document.querySelectorAll('#tabs button')) {
    item.classList.toggle('active', item === button);
  }
  loadPosts();
});

document.getElementById('prev').addEventListener('click', () => { state.page = Math.max(1, state.page - 1); loadPosts(); });
document.getElementById('next').addEventListener('click', () => { state.page += 1; loadPosts(); });

loadCounts();
loadPosts();
setInterval(() => { loadCounts().catch(() => {}); }, 30000);
</script>
</body>
</html>""".replace("__PENDING_LABEL__", f"Pending: {pending}")


class _Handler(BaseHTTPRequestHandler):
    server_version = "JobScraper"

    def __init__(self, *args, db: Database, config: Config, **kwargs):
        self.db = db
        self.config = config
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: object) -> None:
        self._send(
            status,
            json.dumps(value, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            self._send(
                HTTPStatus.OK,
                _html(self.db.counts().pending).encode("utf-8"),
                "text/html; charset=utf-8",
            )
            return
        if parsed.path == "/api/counts":
            self._json(HTTPStatus.OK, self.db.counts().as_dict())
            return
        if parsed.path == "/api/posts":
            query = parse_qs(parsed.query)
            tab = (query.get("tab") or ["unreviewed"])[0]
            if tab not in {"unreviewed", "rejected", "failed", "reviewed"}:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "unknown tab"})
                return
            try:
                page = int((query.get("page") or ["1"])[0])
            except ValueError:
                page = 1
            try:
                self._json(HTTPStatus.OK, self.db.list_posts(tab, page))
            except Exception as exc:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return
        if parsed.path == "/health":
            self._json(HTTPStatus.OK, {"ok": True})
            return
        self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/api/review":
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 10_000:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid body"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
            return
        digest = payload.get("hash") if isinstance(payload, dict) else None
        reviewed = payload.get("reviewed") if isinstance(payload, dict) else None
        if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid Post hash"})
            return
        if not isinstance(reviewed, bool):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "reviewed must be boolean"})
            return
        ok, message = self.db.review_post(digest, reviewed)
        if not ok:
            self._json(HTTPStatus.CONFLICT, {"error": message})
            return
        self._json(HTTPStatus.OK, {"ok": True, "message": message})


def serve(paths: AppPaths, config: Config, *, host: str | None = None, port: int | None = None) -> None:
    db = Database(paths.data_db)
    if not paths.data_db.exists():
        raise RuntimeError("data.db not found. Run `js init` first.")
    bind_host = config.web_host if host is None else host
    bind_port = config.web_port if port is None else port

    def factory(*args, **kwargs):
        return _Handler(*args, db=db, config=config, **kwargs)

    server = ThreadingHTTPServer((bind_host, bind_port), factory)
    print(f"Job Scraper UI: http://{bind_host}:{bind_port}")
    if bind_host not in {"127.0.0.1", "localhost", "::1"}:
        print("Warning: the UI has no authentication and is not bound to loopback.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping UI.")
    finally:
        server.server_close()
