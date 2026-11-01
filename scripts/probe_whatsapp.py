#!/usr/bin/env python3
"""THROWAWAY Phase 0 probe for Job Scraper.

This is not production code and must not be shipped. It checks the
`neonize==0.5.2` assumptions in `init_plan.md` against a real WhatsApp
account.

The probe is read-only. It never sends a WhatsApp message. Any test Post
must be published manually from the phone.

Typical flow (PowerShell):

    .\.venv\Scripts\python scripts\probe_whatsapp.py auth
    .\.venv\Scripts\python scripts\probe_whatsapp.py list
    .\.venv\Scripts\python scripts\probe_whatsapp.py fetch --count 5
    .\.venv\Scripts\python scripts\probe_whatsapp.py fetch --count 5 --repeat 2
    .\.venv\Scripts\python scripts\probe_whatsapp.py paginate --count 5 --pages 5
    .\.venv\Scripts\python scripts\probe_whatsapp.py deleted --count 20

The data directory defaults to `.probe-data` and is intentionally separate
from the real Job Scraper data directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:
    import segno
    from neonize import NewClient, extract_text
    from neonize.events import ConnectedEv, DisconnectedEv, LoggedOutEv
    from neonize.types import MessageServerID
except ImportError as exc:  # pragma: no cover - setup failure
    print(
        "Missing dependency. Run:\n"
        '  .\\.venv\\Scripts\\python -m pip install "neonize==0.5.2"\n'
        f"\nOriginal error: {exc}",
        file=sys.stderr,
    )
    raise SystemExit(2) from exc


# Windows consoles often default to cp1252. Segno's compact QR output uses
# Unicode block characters, so force UTF-8 before any QR is printed.
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


PROBE_VERSION = "0.1.0"
SESSION_NAME = "probe-session.db"
STATE_NAME = "probe-state.json"
QR_NAME = "probe-qr.png"


class ProbeError(RuntimeError):
    """Expected probe failure with a user-facing message."""


def jid_text(jid: Any) -> str:
    """Format a neonize JID without protobuf's multi-line repr."""
    user = getattr(jid, "User", "")
    server = getattr(jid, "Server", "")
    if user and server:
        return f"{user}@{server}"
    return repr(jid)


def normalize_text(text: str) -> str:
    """Probe-only normalization, matching the plan's hash rules."""
    text = unicodedata.normalize("NFKC", text)
    text = text.casefold()
    return " ".join(text.split())


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def message_kind(message: Any) -> str:
    """Return the protobuf message field that carries the text/caption."""
    if message is None:
        return "absent"
    for field in (
        "imageMessage",
        "videoMessage",
        "documentMessage",
        "extendedTextMessage",
    ):
        try:
            if message.HasField(field):
                return field
        except ValueError:
            pass
    if getattr(message, "conversation", ""):
        return "conversation"
    return "other"


def ensure_data_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def state_path(data_dir: Path) -> Path:
    return data_dir / STATE_NAME


def load_state(data_dir: Path) -> dict[str, Any]:
    path = state_path(data_dir)
    if not path.exists():
        return {"channels": {}, "hashes": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProbeError(f"Cannot read probe state {path}: {exc}") from exc
    state.setdefault("channels", {})
    state.setdefault("hashes", {})
    return state


def save_state(data_dir: Path, state: dict[str, Any]) -> None:
    path = state_path(data_dir)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp.replace(path)


def channel_state(state: dict[str, Any], channel: str) -> dict[str, Any]:
    return state["channels"].setdefault(
        channel,
        {
            "seen_ids": [],
            "last_server_id": 0,
            "last_fetched_at": 0,
        },
    )


def record_page(
    data_dir: Path,
    state: dict[str, Any],
    channel: str,
    messages: Any,
) -> list[dict[str, Any]]:
    """Record a page and classify each item as new/duplicate/skipped."""
    ch = channel_state(state, channel)
    seen_ids = set(int(v) for v in ch.get("seen_ids", []))
    hashes: dict[str, str] = state.setdefault("hashes", {})
    rows: list[dict[str, Any]] = []

    for item in messages:
        server_id = int(item.MessageServerID)
        seen_before = server_id in seen_ids
        seen_ids.add(server_id)
        has_message = item.HasField("Message")
        text = extract_text(item.Message) if has_message else ""
        text = text or ""
        digest = text_hash(text) if text.strip() else ""

        if not has_message:
            status = "contentless"
        elif not text.strip():
            status = "empty-text"
        elif seen_before:
            status = "duplicate-id"
        elif digest in hashes:
            status = "duplicate-hash"
        else:
            status = "new"
            hashes[digest] = channel

        rows.append(
            {
                "server_id": server_id,
                "has_message": has_message,
                "status": status,
                "hash": digest,
                "text": text,
            }
        )

        if server_id > ch.get("last_server_id", 0):
            ch["last_server_id"] = server_id
        ch["last_fetched_at"] = int(time.time())
        ch["seen_ids"] = sorted(seen_ids)

    save_state(data_dir, state)
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {
        "new": 0,
        "duplicate-hash": 0,
        "duplicate-id": 0,
        "contentless": 0,
        "empty-text": 0,
    }
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def print_rows(rows: list[dict[str, Any]], max_text: int) -> None:
    for index, row in enumerate(rows, start=1):
        print(
            f"  [{index:02d}] server_id={row['server_id']} "
            f"message={row['has_message']} status={row['status']} "
            f"chars={len(row['text'])}"
        )
        text = row["text"]
        if text:
            preview = text if len(text) <= max_text else text[:max_text] + "..."
            for line in preview.splitlines():
                print(f"       {line}")
        print()


def print_summary(rows: list[dict[str, Any]]) -> None:
    counts = summarize(rows)
    print(
        "  summary: "
        + ", ".join(f"{key}={value}" for key, value in counts.items())
    )


@contextmanager
def connected_client(
    data_dir: Path,
    *,
    allow_qr: bool,
    timeout: float,
    qr_png: Path | None = None,
) -> Iterator[Any]:
    """Connect for one probe command and always stop the Go client."""
    session_db = data_dir / SESSION_NAME
    if not allow_qr:
        if not session_db.exists() or session_db.stat().st_size == 0:
            raise ProbeError(
                "No saved probe session. Run this first:\n"
                f"  {probe_command()} --data-dir {data_dir} auth"
            )

    client = NewClient(str(session_db), uuid="jobscraper-probe")
    connected = threading.Event()
    logged_out = threading.Event()
    qr_seen = threading.Event()
    fatal = threading.Event()
    errors: dict[str, BaseException] = {}

    @client.event(ConnectedEv)
    def on_connected(_client: Any, _event: Any) -> None:
        connected.set()

    @client.event(LoggedOutEv)
    def on_logged_out(_client: Any, _event: Any) -> None:
        errors["fatal"] = ProbeError("WhatsApp logged out; run auth again.")
        logged_out.set()
        fatal.set()

    @client.event(DisconnectedEv)
    def on_disconnected(_client: Any, _event: Any) -> None:
        # Disconnect can happen during normal shutdown. Do not treat it as
        # fatal after ConnectedEv has fired.
        if not connected.is_set():
            errors.setdefault(
                "fatal", ProbeError("Disconnected before a session was ready.")
            )
            fatal.set()

    def on_qr(_client: Any, qr_data: bytes) -> None:
        qr_seen.set()
        if not allow_qr:
            print(
                "QR requested but this command has no QR output. "
                "Run auth first.",
                file=sys.stderr,
            )
            return
        print("\nScan this QR with WhatsApp on the test phone:")
        if qr_png is not None:
            qr_png.parent.mkdir(parents=True, exist_ok=True)
            segno.make_qr(qr_data).save(str(qr_png), scale=6, border=2)
            print(f"QR image: {qr_png}")
        segno.make_qr(qr_data).terminal(compact=True)
        print("Waiting for the phone to link...\n")

    client.event.qr(on_qr)

    def run_connect() -> None:
        try:
            client.connect()
        except BaseException as exc:  # noqa: BLE001 - surfaced on main thread
            errors["connect"] = exc

    worker = threading.Thread(target=run_connect, name="probe-connect", daemon=False)
    worker.start()
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if connected.is_set():
                break
            if logged_out.is_set() or fatal.is_set() or "connect" in errors:
                break
            if qr_seen.is_set() and not allow_qr:
                break
            time.sleep(0.2)

        if "connect" in errors:
            raise ProbeError(f"connect() failed: {errors['connect']}")
        if "fatal" in errors:
            raise errors["fatal"]
        if not connected.is_set():
            if qr_seen.is_set() and not allow_qr:
                raise ProbeError(
                    "A QR code was requested, so this is not a saved session. "
                    "Run auth first."
                )
            raise ProbeError(
                f"Timed out after {timeout:g}s waiting for ConnectedEv. "
                "If this is a new session, run auth and scan the QR."
            )

        me = client.get_me()
        print(f"Connected as: {jid_text(me.JID)}")
        push_name = getattr(me, "PushName", "")
        if push_name:
            print(f"Push name: {push_name}")
        print()
        yield client
    finally:
        stop_started = time.monotonic()
        try:
            client.stop()
        except BaseException as exc:  # noqa: BLE001 - probe reports and continues
            print(f"stop() raised: {exc}", file=sys.stderr)
        worker.join(timeout=30)
        elapsed = (time.monotonic() - stop_started) * 1000
        print(
            f"stop() returned in {elapsed:.0f} ms; "
            f"connect thread alive={worker.is_alive()}",
            file=sys.stderr,
        )


def probe_command() -> str:
    return f'"{sys.executable}" scripts/probe_whatsapp.py'


def get_channels(client: Any) -> list[Any]:
    channels = list(client.get_subscribed_newletters())
    if not channels:
        raise ProbeError(
            "No subscribed Channels found. Follow the test Channel on the "
            "test phone first, then retry."
        )
    return channels


def channel_name(meta: Any) -> str:
    try:
        if meta.HasField("ThreadMeta") and meta.ThreadMeta.HasField("Name"):
            return meta.ThreadMeta.Name.Text or "(unnamed)"
    except (AttributeError, ValueError):
        pass
    return "(unnamed)"


def channel_jid(meta: Any) -> str:
    return jid_text(meta.ID)


def print_channel(index: int, meta: Any) -> None:
    subscribers = 0
    try:
        subscribers = int(meta.ThreadMeta.SubscriberCount)
    except (AttributeError, ValueError):
        pass
    print(
        f"  [{index}] {channel_name(meta)}\n"
        f"       jid={channel_jid(meta)} subscribers={subscribers} "
        f"state={getattr(meta, 'State', '?')}"
    )


def choose_channel(channels: list[Any], selector: str | None) -> Any:
    if selector is None:
        if len(channels) == 1:
            return channels[0]
        raise ProbeError(
            "More than one Channel found. Choose one with --channel <index|jid>."
        )

    if selector.isdigit():
        index = int(selector)
        if index < 1 or index > len(channels):
            raise ProbeError(f"--channel index must be 1..{len(channels)}")
        return channels[index - 1]

    for meta in channels:
        if channel_jid(meta) == selector:
            return meta
        if channel_name(meta).casefold() == selector.casefold():
            return meta

    # Also allow the user ID without @newsletter.
    for meta in channels:
        if channel_jid(meta).split("@", 1)[0] == selector:
            return meta
    raise ProbeError(f"Channel not found: {selector}")


def cmd_auth(args: argparse.Namespace) -> int:
    data_dir = ensure_data_dir(Path(args.data_dir))
    qr_png = data_dir / QR_NAME
    timeout = args.timeout or 300.0
    print(f"Probe data directory: {data_dir.resolve()}")
    print(f"Session database:   {(data_dir / SESSION_NAME).resolve()}")
    print("A new session will print a QR. Existing sessions resume silently.\n")
    with connected_client(
        data_dir,
        allow_qr=True,
        timeout=timeout,
        qr_png=qr_png,
    ):
        pass
    session_db = data_dir / SESSION_NAME
    print(f"\nSession file: {session_db.resolve()}")
    print(f"Session bytes: {session_db.stat().st_size if session_db.exists() else 0}")
    print("Run `list` now. It must not print a QR.")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    data_dir = ensure_data_dir(Path(args.data_dir))
    timeout = args.timeout or 30.0
    with connected_client(data_dir, allow_qr=False, timeout=timeout) as client:
        channels = get_channels(client)
        print(f"Subscribed Channels: {len(channels)}")
        for index, meta in enumerate(channels, start=1):
            print_channel(index, meta)
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    data_dir = ensure_data_dir(Path(args.data_dir))
    timeout = args.timeout or 30.0
    with connected_client(data_dir, allow_qr=False, timeout=timeout) as client:
        channels = get_channels(client)
        meta = choose_channel(channels, args.channel)
        channel = channel_jid(meta)
        print(f"Channel: {channel_name(meta)} ({channel})")
        state = load_state(data_dir)

        for run in range(1, args.repeat + 1):
            messages = list(
                client.get_newsletter_messages(
                    meta.ID,
                    args.count,
                    MessageServerID(0),
                )
            )
            print(f"\nLatest page, run {run}/{args.repeat}, count={args.count}")
            rows = record_page(data_dir, state, channel, messages)
            print_rows(rows, args.max_text)
            print_summary(rows)
            if run < args.repeat:
                time.sleep(1.0)

        # Show the saved cursor and let the user run fetch again later.
        ch = channel_state(state, channel)
        print(
            f"\nSaved cursor: last_server_id={ch['last_server_id']} "
            f"seen_ids={len(ch['seen_ids'])}"
        )
    return 0


def cmd_paginate(args: argparse.Namespace) -> int:
    data_dir = ensure_data_dir(Path(args.data_dir))
    timeout = args.timeout or 30.0
    with connected_client(data_dir, allow_qr=False, timeout=timeout) as client:
        channels = get_channels(client)
        meta = choose_channel(channels, args.channel)
        channel = channel_jid(meta)
        print(f"Channel: {channel_name(meta)} ({channel})")
        state = load_state(data_dir)

        messages = list(
            client.get_newsletter_messages(
                meta.ID,
                args.count,
                MessageServerID(0),
            )
        )
        if not messages:
            print("Latest page is empty. Is the Channel active?")
            return 0

        print(f"\nPage 1: latest, count={args.count}")
        rows = record_page(data_dir, state, channel, messages)
        print_rows(rows, args.max_text)
        print_summary(rows)

        ids = [int(item.MessageServerID) for item in messages]
        cursor = min(ids)
        previous_ids = set(ids)

        for page_number in range(2, args.pages + 1):
            time.sleep(1.0)
            older = list(
                client.get_newsletter_messages(
                    meta.ID,
                    args.count,
                    MessageServerID(cursor),
                )
            )
            if not older:
                print(f"\nPage {page_number}: empty; reached the end.")
                break

            older_ids = [int(item.MessageServerID) for item in older]
            print(
                f"\nPage {page_number}: before={cursor}, "
                f"ids={min(older_ids)}..{max(older_ids)}"
            )
            rows = record_page(data_dir, state, channel, older)
            print_rows(rows, args.max_text)
            print_summary(rows)

            if set(older_ids) == previous_ids:
                print(
                    "  WARNING: same page returned again; stopping to avoid "
                    "an infinite loop."
                )
                break

            previous_ids = set(older_ids)
            cursor = min(older_ids)

        ch = channel_state(state, channel)
        print(
            f"\nPagination finished. last_server_id={ch['last_server_id']} "
            f"seen_ids={len(ch['seen_ids'])}"
        )
    return 0


def cmd_deleted(args: argparse.Namespace) -> int:
    """Look for a contentless/deleted item without assuming one exists."""
    data_dir = ensure_data_dir(Path(args.data_dir))
    timeout = args.timeout or 30.0
    with connected_client(data_dir, allow_qr=False, timeout=timeout) as client:
        channels = get_channels(client)
        meta = choose_channel(channels, args.channel)
        channel = channel_jid(meta)
        print(f"Channel: {channel_name(meta)} ({channel})")
        messages = list(
            client.get_newsletter_messages(
                meta.ID,
                args.count,
                MessageServerID(0),
            )
        )
        print(f"Fetched {len(messages)} items; checking Message presence.\n")
        contentless = 0
        for index, item in enumerate(messages, start=1):
            has_message = item.HasField("Message")
            text = extract_text(item.Message) if has_message else ""
            if not has_message:
                contentless += 1
            print(
                f"  [{index:02d}] server_id={int(item.MessageServerID)} "
                f"kind={message_kind(item.Message) if has_message else 'absent'} "
                f"has_message={has_message} chars={len(text or '')} "
                f"text={(text or '')[:80]!r}"
            )
        print(f"\nContentless/deleted candidates: {contentless}")
        if contentless == 0:
            print(
                "INCONCLUSIVE: no contentless Post in this window. "
                "Try a larger --count or a Channel with deleted Posts."
            )
        else:
            print(
                "PASS (probe did not crash). Skips are expected to be safe; "
                "the production sync skips absent Message values."
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="THROWAWAY Phase 0 probe for Job Scraper (read-only).",
    )
    parser.add_argument(
        "--data-dir",
        default=".probe-data",
        help="scratch directory for session, QR, and probe state",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="connection timeout in seconds (auth default 300; others 30)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "auth",
        help="link the test phone by QR and save the scratch session",
    )
    sub.add_parser("list", help="list already-followed Channels")

    fetch = sub.add_parser("fetch", help="fetch the latest page")
    fetch.add_argument("--count", type=int, default=5)
    fetch.add_argument("--repeat", type=int, default=1)
    fetch.add_argument("--channel", default=None, help="1-based index or JID")
    fetch.add_argument("--max-text", type=int, default=800)

    paginate = sub.add_parser("paginate", help="fetch older pages with before=")
    paginate.add_argument("--count", type=int, default=5)
    paginate.add_argument("--pages", type=int, default=5)
    paginate.add_argument("--channel", default=None, help="1-based index or JID")
    paginate.add_argument("--max-text", type=int, default=800)

    deleted = sub.add_parser(
        "deleted",
        help="inspect a page for contentless/deleted Posts",
    )
    deleted.add_argument("--count", type=int, default=20)
    deleted.add_argument("--channel", default=None, help="1-based index or JID")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "count", None) is not None and args.count < 1:
        parser.error("--count must be >= 1")
    if getattr(args, "pages", None) is not None and args.pages < 1:
        parser.error("--pages must be >= 1")
    if getattr(args, "repeat", None) is not None and args.repeat < 1:
        parser.error("--repeat must be >= 1")

    commands = {
        "auth": cmd_auth,
        "list": cmd_list,
        "fetch": cmd_fetch,
        "paginate": cmd_paginate,
        "deleted": cmd_deleted,
    }
    try:
        return commands[args.command](args)
    except ProbeError as exc:
        print(f"\nPROBE ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:  # pragma: no cover - real probe debugging
        print(f"\nUNEXPECTED ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
