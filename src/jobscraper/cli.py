"""`js` command line entry point."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, TextIO

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from filelock import FileLock, Timeout as FileLockTimeout

from . import __version__
from .ai import AIFatalError
from .config import (
    AI_BACKENDS,
    Config,
    ConfigError,
    _atomic_write_json,
    api_key_source,
    edit_config_file,
    edit_text_in_editor,
    effective_keywords,
    legacy_secrets_warning,
    load_config,
    save_api_key,
    save_config,
    set_config_value,
    set_filter_keywords,
    set_filter_mode,
    set_filter_prompt,
    validate_config,
)
from .db import Database, DatabaseError
from .errors import FetchLocked, WhatsAppError
from .models import ClassifyResult, FetchResult
from .paths import AppPaths, default_data_root, setup_logging
from .scheduler import SchedulerError, install, print_plan, remove, status as schedule_status
from .status import _when, render_status

EXIT_OK = 0
EXIT_ERROR = 1
EXTERNAL_SOURCES: dict[str, str] = {"wuzzuf": "Wuzzuf"}


class CliError(RuntimeError):
    pass


@contextmanager
def _exclusive_lock(path: Path, message: str) -> Iterator[None]:
    lock = FileLock(str(path))
    try:
        lock.acquire(timeout=0)
    except FileLockTimeout as exc:
        raise CliError(message) from exc
    try:
        yield
    finally:
        if lock.is_locked:
            lock.release()


def _paths_and_config(
    args: argparse.Namespace,
    *,
    create: bool = False,
    import_legacy: bool = True,
) -> tuple[AppPaths, Config]:
    paths = AppPaths.create(args.data_dir, import_legacy=import_legacy).ensure()
    setup_logging(paths, verbose=bool(getattr(args, "verbose", False)))
    config = load_config(paths, create=create)
    return paths, config


def _db(paths: AppPaths) -> Database:
    database = Database(paths.data_db)
    database.initialize()
    return database


def _print_fetch_result(result: FetchResult) -> None:
    if result.skipped:
        print(result.message)
        return
    if result.channels_total > 0 or not result.sources:
        print(
            f"Fetch: {result.channels_ok}/{result.channels_total} Channels ok, "
            f"{result.channels_failed} failed, {result.new_posts} new Posts."
        )
    wa_info = result.sources.get("whatsapp")
    if wa_info and wa_info.get("error"):
        print(f"[whatsapp] error: {wa_info['error']}")
    for key, info in result.sources.items():
        if key == "whatsapp":
            continue
        if info.get("error"):
            print(f"[{key}] error: {info['error']}")
        else:
            parts = [
                f"{info.get('new', 0)} new",
                f"{info.get('skipped_seen', 0)} skipped (seen)",
            ]
            if info.get("filtered_out") is not None:
                parts.append(f"{info['filtered_out']} filtered out")
            parts.append(f"{info.get('fetched', 0)} fetched")
            error_count = int(info.get("errors", 0) or 0)
            if error_count:
                parts.append(f"{error_count} errors")
            print(f"[{key}] " + ", ".join(parts))
    if result.message:
        print(result.message)
    for error in result.errors:
        print(f"  Error: {error}")


class _ClassifyProgress:
    """Render classification progress without adding a dependency."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream or sys.stdout
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.last_done = -1
        self.width = 0

    def __call__(
        self, done: int, total: int, note: str, result: ClassifyResult
    ) -> None:
        if not self.tty and done not in (0, total) and done - self.last_done < 10:
            return
        percent = int(done * 100 / total) if total else 100
        line = (
            f"Classify: {done}/{total} ({percent}%) | "
            f"matched {result.matched}, rejected {result.rejected}, "
            f"failed {result.failed}"
        )
        if note:
            line += f" | {note}"
        if self.tty:
            self.width = max(self.width, len(line))
            self.stream.write("\r" + line.ljust(self.width))
        else:
            self.stream.write(line + "\n")
        self.stream.flush()
        self.last_done = done

    def finish(self) -> None:
        if self.tty and self.width:
            self.stream.write("\n")
            self.stream.flush()


def cmd_init(args: argparse.Namespace) -> int:
    paths = AppPaths.create(args.data_dir).ensure()
    setup_logging(paths, verbose=bool(args.verbose))
    config = load_config(paths, create=True)
    _db(paths)
    print(f"Initialized Job Scraper in {paths.root}")
    print(f"Config: {paths.config}")
    print(f"Database: {paths.data_db}")
    print("Next: `js auth`, then `js channels`.")
    return EXIT_OK


def cmd_auth(args: argparse.Namespace) -> int:
    from .whatsapp import WhatsAppSession

    paths, _config = _paths_and_config(args, create=True)
    _db(paths)
    with _exclusive_lock(
        paths.lock("whatsapp.lock"),
        "WhatsApp is busy with another command. Try again shortly.",
    ):
        session = WhatsAppSession(
            paths.session_db,
            allow_qr=True,
            timeout=None,
            qr_path=paths.root / "login-qr.png",
        )
        try:
            print("Starting WhatsApp login. Scan the terminal QR with the test phone.")
            session.start()
            print(f"Connected as: {session.my_jid() or '(unknown)'}")
            if session.push_name():
                print(f"Push name: {session.push_name()}")
            print(f"Session file: {paths.session_db}")
        finally:
            session.stop()
            if os.name != "nt" and paths.session_db.exists():
                try:
                    paths.session_db.chmod(0o600)
                except OSError:
                    pass
            (paths.root / "login-qr.png").unlink(missing_ok=True)
    print("Saved. `js channels` will reuse this session.")
    return EXIT_OK


def _channel_line(index: int, channel: dict) -> str:
    mark = "x" if channel["enabled"] else " "
    return (
        f"[{mark}] {index}. {channel['name']} ({channel['jid']}) "
        f"server_id={channel['last_server_id']}"
    )


def _resolve_channel(channels: list[dict], token: str) -> dict:
    token = token.strip()
    if token.isdigit():
        index = int(token)
        if 1 <= index <= len(channels):
            return channels[index - 1]
        raise CliError(f"Channel number out of range: {token}")
    for channel in channels:
        if channel["jid"] == token or channel["name"].casefold() == token.casefold():
            return channel
    raise CliError(f"Unknown Channel: {token}")


def _enable_windows_ansi() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def _picker_output() -> object | None:
    """Force ANSI output on Windows.

    prompt_toolkit checks the process console handle for VT support. In a
    frozen app under ConPTY/winpty that handle can be missing, so the picker
    crashes before drawing. ANSI works in every Windows 10 terminal.
    """
    if os.name != "nt":
        return None
    _enable_windows_ansi()
    try:
        from prompt_toolkit.output.vt100 import Vt100_Output

        return Vt100_Output.from_pty(sys.stdout)
    except Exception:
        return None


def _ask_channel_checkbox(channels: list[dict]) -> list[str] | None:
    """Show the multi-select checkbox and return the chosen Channel JIDs."""
    import questionary

    choices = [
        questionary.Choice(
            title=f"{channel['name']}  ({channel['jid']})",
            value=channel["jid"],
            checked=bool(channel["enabled"]),
        )
        for channel in channels
    ]
    options = {}
    output = _picker_output()
    if output is not None:
        options["output"] = output
    return questionary.checkbox(
        "Select Channels to collect:", choices=choices, **options
    ).ask()


def _channel_picker(channels: list[dict]) -> list[dict] | None:
    """Run the multi-select TUI. Returns updated Channel rows or None."""
    selected = _ask_channel_checkbox(channels)
    if selected is None:
        return None
    enabled = set(selected)
    return [
        {**channel, "enabled": int(channel["jid"] in enabled)} for channel in channels
    ]


def _toggle_channels_text(channels: list[dict], db: Database) -> int:
    """Fallback for non-interactive stdin."""
    for index, channel in enumerate(channels, 1):
        print(_channel_line(index, channel))
    print("Toggle with numbers: comma-separated. Prefix a number with '-' to disable.")
    raw = input("Channels to toggle (Enter keeps current): ").strip()
    changed = 0
    for token in raw.replace(",", " ").split():
        disable = token.startswith(("-", "!"))
        value = token[1:] if disable else token
        channel = _resolve_channel(channels, value)
        changed += int(db.set_channel_enabled(channel["jid"], not disable))
    return changed


def cmd_channels(args: argparse.Namespace) -> int:
    from .whatsapp import WhatsAppSession

    paths, _config = _paths_and_config(args, create=True)
    db = _db(paths)
    with _exclusive_lock(
        paths.lock("whatsapp.lock"),
        "WhatsApp is busy with another command. Try again shortly.",
    ):
        session = WhatsAppSession(paths.session_db, allow_qr=False, timeout=30)
        try:
            session.start()
            db.sync_channels(session.list_channels())
        finally:
            session.stop()

    channels = db.list_channels()
    if not channels:
        print("No subscribed Channels found. Follow a Channel on WhatsApp first.")
        return EXIT_OK

    if args.all and args.none:
        raise CliError("Use only one of --all and --none")
    changed = 0
    if args.all:
        changed = db.set_all_channels_enabled(True)
    elif args.none:
        changed = db.set_all_channels_enabled(False)
    else:
        for token in args.enable or []:
            changed += int(db.set_channel_enabled(_resolve_channel(channels, token)["jid"], True))
        for token in args.disable or []:
            changed += int(db.set_channel_enabled(_resolve_channel(channels, token)["jid"], False))
        if not args.enable and not args.disable:
            if sys.stdin.isatty() and sys.stdout.isatty():
                try:
                    picked = _channel_picker(channels)
                except KeyboardInterrupt:
                    picked = None
                if picked is None:
                    print("Cancelled. No changes saved.")
                    return EXIT_OK
                previous = {channel["jid"]: bool(channel["enabled"]) for channel in channels}
                for channel in picked:
                    enabled = bool(channel["enabled"])
                    if enabled != previous[channel["jid"]]:
                        changed += int(db.set_channel_enabled(channel["jid"], enabled))
            else:
                changed = _toggle_channels_text(channels, db)

    print(f"Saved. {changed} Channel selection(s) changed.")
    for index, channel in enumerate(db.list_channels(), 1):
        print(_channel_line(index, channel))
    return EXIT_OK


def _observed_source_values(
    db: Database, source_key: str, limit: int = 20
) -> tuple[list[str], list[str]]:
    roles: set[str] = set()
    levels: set[str] = set()
    with db.connection() as connection:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(posts)").fetchall()
        }
        if "categories" not in columns and "career_level" not in columns:
            return [], []
        rows = connection.execute(
            """
            SELECT DISTINCT p.categories, p.career_level
            FROM posts p
            JOIN post_sources ps ON ps.post_hash = p.hash
            WHERE ps.source_key = ?
              AND (
                (p.categories IS NOT NULL AND TRIM(p.categories) != '')
                OR (p.career_level IS NOT NULL AND TRIM(p.career_level) != '')
              )
            """,
            (source_key,),
        ).fetchall()
    for row in rows:
        raw_roles = row["categories"]
        if raw_roles:
            for part in str(raw_roles).split(","):
                cleaned = part.strip()
                if cleaned:
                    roles.add(cleaned)
        raw_level = row["career_level"]
        if raw_level:
            cleaned = str(raw_level).strip()
            if cleaned:
                levels.add(cleaned)
    return (
        sorted(roles, key=str.casefold)[:limit],
        sorted(levels, key=str.casefold)[:limit],
    )


def _set_external_source_enabled(
    paths: AppPaths, source_key: str, enabled: bool
) -> Config:
    try:
        raw = json.loads(paths.config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read {paths.config}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config.json must contain a JSON object")
    current = Config.from_dict(raw)
    validate_config(current)
    sources = raw.get("sources")
    if sources is None:
        sources = {}
        raw["sources"] = sources
    if not isinstance(sources, dict):
        raise ConfigError("config.json `sources` must be an object")
    entry = sources.get(source_key)
    if entry is None:
        entry = {}
        sources[source_key] = entry
    if not isinstance(entry, dict):
        raise ConfigError(f"config.json `sources.{source_key}` must be an object")
    entry["enabled"] = bool(enabled)
    updated = Config.from_dict(raw)
    validate_config(updated)
    _atomic_write_json(paths.config, raw)
    return updated


def _source_line(
    key: str, name: str, enabled: bool, row: dict | None
) -> str:
    state = "enabled" if enabled else "disabled"
    last_fetched = _when(row.get("last_fetched_at") if row else None)
    line = f"[{'x' if enabled else ' '}] {name} ({key}) {state}; fetched {last_fetched}"
    if row and row.get("last_error"):
        line += f"; error: {row['last_error']}"
    return line


def cmd_sources(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    command = args.sources_command or "list"
    if command in ("enable", "disable"):
        source_key = args.name
        enabled = command == "enable"
        updated = _set_external_source_enabled(paths, source_key, enabled)
        db = _db(paths)
        name = EXTERNAL_SOURCES[source_key]
        db.upsert_source(source_key, name=name, kind=source_key, enabled=enabled)
        row = db.get_source(source_key)
        verb = "Enabled" if enabled else "Disabled"
        print(f"{verb} source: {source_key}")
        print(_source_line(source_key, name, updated.wuzzuf.enabled, row))
        return EXIT_OK

    db = _db(paths)
    db_sources = {str(row["source_key"]): row for row in db.list_sources()}
    entries: list[tuple[str, str, bool, dict | None]] = [
        (
            "wuzzuf",
            EXTERNAL_SOURCES["wuzzuf"],
            bool(config.wuzzuf.enabled),
            db_sources.pop("wuzzuf", None),
        )
    ]
    for key in sorted(db_sources):
        row = db_sources[key]
        entries.append((key, str(row["name"]), bool(row["enabled"]), row))

    print("External Sources:")
    for key, name, enabled, row in entries:
        print("  " + _source_line(key, name, enabled, row))

    roles, levels = _observed_source_values(db, "wuzzuf")
    if roles or levels:
        print("")
        print("Observed Wuzzuf values (for optional filters in config.json):")
        if roles:
            print("  work_roles: " + ", ".join(roles))
        if levels:
            print("  career_levels: " + ", ".join(levels))
    return EXIT_OK


def cmd_ai(args: argparse.Namespace) -> int:
    from .ai_picker import run_ai_picker

    paths, config = _paths_and_config(args, create=True)
    run_ai_picker(paths, config)
    return EXIT_OK


def cmd_filter(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    command = args.filter_command or "show"
    if command == "set":
        if not args.include.strip():
            raise CliError("keyword list is empty")
        set_filter_keywords(
            config, [part.strip() for part in args.include.split(",") if part.strip()]
        )
        save_config(paths, config)
        print(f"Saved {len(effective_keywords(config))} keyword(s).")
        if config.filter_mode == "ai":
            print("Filter mode is still AI. Run `js filter mode keywords` to use them.")
    elif command == "edit":
        text = edit_text_in_editor("\n".join(config.filter_keywords) + "\n")
        keywords = [line.strip() for line in text.splitlines() if line.strip()]
        if not keywords:
            raise CliError("keyword list is empty; the old Filter was kept")
        set_filter_keywords(config, keywords)
        save_config(paths, config)
        print(f"Saved {len(effective_keywords(config))} keyword(s).")
    elif command == "mode":
        from .ai import resolve_backend_binary

        if args.mode == "ai" and config.ai_backend != "api":
            if resolve_backend_binary(config.ai_backend, config.ai_binary_path) is None:
                raise CliError(
                    f"AI backend `{config.ai_backend}` binary not found. "
                    "Install it or set ai.binary_path before switching to AI mode."
                )
        set_filter_mode(config, args.mode)
        save_config(paths, config)
        print(f"Filter mode: {config.filter_mode}")
        if config.filter_mode == "ai" and config.classify_when == "on_fetch":
            print(
                "AI mode is active. classify.when = on_fetch, so every fetch will "
                "call the AI model.\nFor a local model or cost control, run:\n"
                "  js config set classify.when manual\n  js classify"
            )
    elif command == "ai":
        if args.prompt is not None:
            set_filter_prompt(config, args.prompt)
        elif args.edit:
            set_filter_prompt(config, edit_text_in_editor(config.filter_ai_prompt))
        else:
            raise CliError("use --prompt TEXT or --edit")
        if not config.filter_ai_prompt.strip():
            raise CliError("AI prompt is empty; the old Filter was kept")
        save_config(paths, config)
        print("Saved AI prompt.")
        if config.filter_mode != "ai":
            print("Run `js filter mode ai` to switch to AI mode.")
    elif command == "show":
        print(f"Mode: {config.filter_mode}")
        print(f"Version: {config.filter_version}")
        if config.filter_mode == "keywords":
            print("Keywords:")
            for keyword in effective_keywords(config):
                print(f"  - {keyword}")
            if not effective_keywords(config):
                print("  (not configured)")
        else:
            print("AI prompt:")
            print(config.filter_ai_prompt or "(not configured)")
            isolation = AI_BACKENDS.get(config.ai_backend, "unknown")
            print(f"AI backend: {config.ai_backend} ({isolation})")
            if config.ai_backend == "api":
                print(f"AI endpoint: {config.ai_base_url or '(not configured)'}")
                print(f"AI model: {config.ai_model or '(not configured)'}")
            else:
                print(f"AI model: {config.ai_model or '(default)'}")
    return EXIT_OK


def _config_reference(paths: AppPaths, config: Config) -> str:
    keywords = ", ".join(effective_keywords(config)) or "(empty)"
    prompt = "(set)" if config.filter_ai_prompt.strip() else "(empty)"
    try:
        source = api_key_source(paths)
    except ConfigError:
        api_key = "(keyring unavailable; set JOBSCRAPER_AI_API_KEY)"
    else:
        if source == "environment":
            api_key = "(set via environment)"
        elif source == "keyring":
            api_key = "(set in OS keyring)"
        else:
            api_key = "(not set)"
    lines = [
        f"Config:  {paths.config}",
        "Secrets: OS keyring (scoped to data directory)",
        "",
        "How to edit",
        "  js config set KEY VALUE      set one setting (validated before saving)",
        "  js config edit               open config.json in your editor",
        "  js config show               print effective settings as JSON",
        "  js config validate           check config.json",
        "  js config path               print the config file path",
        "  js config set ai.api_key -   read the AI key from stdin",
        "",
        "Filter shortcuts",
        '  js filter set --include "backend,full stack"',
        "  js filter edit               edit keywords in your editor",
        "  js filter mode keywords|ai   switch the active Filter mode",
        "  js filter ai --prompt TEXT   or --edit",
        "  js filter show               show the current Filter",
        "",
        "Settings",
        f"  fetch.interval_minutes = {config.fetch_interval_minutes}",
        "    Minutes between scheduled fetches. Range 5-1440; default 15.",
        "    Change: js config set fetch.interval_minutes 30",
        "    Apply:  js schedule install",
        "",
        f"  classify.when = {config.classify_when}",
        "    default on_fetch. on_fetch: js fetch classifies new Posts automatically.",
        "    manual: new Posts stay Pending until js classify.",
        "    Change: js config set classify.when manual",
        "",
        f"  filter.mode = {config.filter_mode}",
        "    default keywords. keywords: any keyword match; ai: ask the AI endpoint.",
        "    The two modes are exclusive.",
        "    Change: js filter mode ai",
        "",
        f"  filter.keywords = {keywords}",
        "    Include-only list; case-insensitive whole-word matches. Default empty.",
        '    Change: js filter set --include "backend,full stack"',
        "",
        f"  filter.ai_prompt = {prompt}",
        "    Criteria sent to the AI model in AI mode. Default empty.",
        "    Change: js filter ai --edit",
        "",
        f"  ai.backend = {config.ai_backend}",
        f"    default api. Supported: {', '.join(AI_BACKENDS)}.",
        "    Switching to a CLI preset sets classify.when to manual to guard quota.",
        "    Change: js config set ai.backend claude",
        "",
        f"  ai.base_url = {config.ai_base_url}",
        "    default http://127.0.0.1:11434/v1. OpenAI-compatible endpoint. Required for api backend in AI mode.",
        "    Change: js config set ai.base_url http://127.0.0.1:11434/v1",
        "",
        f"  ai.model = {config.ai_model or '(empty)'}",
        "    Model ID. Required for api backend; optional override for CLI presets.",
        "    Change: js config set ai.model qwen2.5:7b",
        "",
        f"  ai.binary_path = {config.ai_binary_path or '(auto)'}",
        "    Optional explicit binary path for CLI presets. Empty enables auto-discovery.",
        "    Change: js config set ai.binary_path /path/to/claude",
        "",
        f"  ai.timeout_seconds = {config.ai_timeout_seconds}",
        "    Seconds to wait for one AI request. Range 5-600; default 180.",
        "    Raise it for slow local models that need more than 3 minutes.",
        "    Change: js config set ai.timeout_seconds 300",
        "",
        f"  ai.batch_size = {config.ai_batch_size}",
        "    Posts per AI classification batch. Range 1-50; default 10.",
        "    Change: js config set ai.batch_size 10",
        "",
        f"  ai.api_key = {api_key}",
        "    Stored in OS keyring, never in config.json or secrets.json. Default not set.",
        "    Change: js config set ai.api_key -",
        "    Env:    JOBSCRAPER_AI_API_KEY overrides the saved key.",
        "",
        f"  web.host = {config.web_host}",
        "    default 127.0.0.1. Address for js ui. Keep local-only access.",
        "    Change: js config set web.host 127.0.0.1",
        "",
        f"  web.port = {config.web_port}",
        "    Port for js ui. Range 1-65535; default 8765.",
        "    Change: js config set web.port 9000",
        "",
        "Read-only (managed automatically)",
        f"  schema_version = {config.schema_version}",
        f"  filter.version = {config.filter_version}",
        "    Bumped when the Filter changes; stored on each classification.",
        f"  filter.fingerprint = {config.filter_fingerprint}",
        "    Hash of the Filter; detects manual edits.",
    ]
    legacy_warning = legacy_secrets_warning(paths)
    if legacy_warning:
        lines.extend(["", legacy_warning])
    return "\n".join(lines)


def cmd_config(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args, create=True)
    command = args.config_command or "help"
    if command == "help":
        print(_config_reference(paths, config))
        return EXIT_OK
    if command == "show":
        legacy_warning = legacy_secrets_warning(paths)
        if legacy_warning:
            print(legacy_warning, file=sys.stderr)
        print(json.dumps(config.to_dict(), ensure_ascii=False, indent=2))
        return EXIT_OK
    if command == "path":
        print(paths.config)
        return EXIT_OK
    if command == "validate":
        validate_config(config, require_filter=False)
        print("config.json is valid.")
        return EXIT_OK
    if command == "edit":
        edit_config_file(paths)
        print(f"Saved {paths.config}")
        return EXIT_OK
    if command == "set":
        key = args.key.strip()
        value = args.value
        if key == "ai.api_key":
            if value is None or value == "-":
                if sys.stdin.isatty():
                    value = getpass.getpass("AI API key: ").strip()
                else:
                    value = sys.stdin.read().strip()
            if not value:
                value = os.environ.get("JOBSCRAPER_AI_API_KEY", "").strip()
            if not value:
                raise CliError("API key is empty; not saved")
            save_api_key(paths, value)
            print("Saved AI API key to OS keyring.")
            legacy_warning = legacy_secrets_warning(paths)
            if legacy_warning:
                print(legacy_warning, file=sys.stderr)
            return EXIT_OK
        if value is None:
            raise CliError("a value is required")
        if key == "filter.mode" and value.strip() == "ai" and config.ai_backend != "api":
            from .ai import resolve_backend_binary

            if resolve_backend_binary(config.ai_backend, config.ai_binary_path) is None:
                raise CliError(
                    f"AI backend `{config.ai_backend}` binary not found. "
                    "Install it or set ai.binary_path before switching to AI mode."
                )
        warning = set_config_value(config, key, value)
        save_config(paths, config)
        print(f"Set {key}.")
        if warning:
            print(warning)
        if key == "fetch.interval_minutes":
            print("Schedule changed in config. Run `js schedule install` to apply it.")
        return EXIT_OK
    raise CliError("unknown config command")


def cmd_fetch(args: argparse.Namespace) -> int:
    from .classify import run_classify
    from .fetch import run_fetch

    paths, config = _paths_and_config(args)
    legacy_warning = legacy_secrets_warning(paths)
    if legacy_warning:
        print(legacy_warning, file=sys.stderr)
    db = _db(paths)
    try:
        if getattr(args, "source", None) is not None:
            result = run_fetch(paths, config, db, source=args.source)
        else:
            result = run_fetch(paths, config, db)
    except (FetchLocked, ValueError) as exc:
        raise CliError(str(exc)) from exc
    _print_fetch_result(result)
    if result.skipped or (result.channels_total == 0 and result.sources_total == 0):
        return EXIT_OK

    if config.classify_when != "on_fetch":
        print(
            f"Classification: {config.filter_mode}, manual. "
            "Run `js classify` when ready."
        )
        try:
            validate_config(config, require_filter=True)
        except ConfigError as exc:
            print(f"Warning: {exc}")
            print("New Posts stay Pending.")
        return EXIT_OK

    try:
        validate_config(config, require_filter=True)
    except ConfigError as exc:
        print(f"Classification: {config.filter_mode} skipped - {exc}")
        print("New Posts stay Pending.")
        return EXIT_OK

    print(f"Classification: {config.filter_mode}, on_fetch.")
    progress = _ClassifyProgress()
    try:
        classified = run_classify(paths, config, db, progress=progress)
    except ConfigError as exc:
        print(f"Classification skipped: {exc}")
        print("Fetch completed; Posts remain Pending.")
        return EXIT_OK
    finally:
        progress.finish()
    print(classified.message)
    return EXIT_OK


def cmd_classify(args: argparse.Namespace) -> int:
    from .classify import run_classify

    paths, config = _paths_and_config(args)
    legacy_warning = legacy_secrets_warning(paths)
    if legacy_warning:
        print(legacy_warning, file=sys.stderr)
    db = _db(paths)
    progress = _ClassifyProgress()
    try:
        result: ClassifyResult = run_classify(
            paths, config, db, progress=progress
        )
    finally:
        progress.finish()
    print(result.message)
    return EXIT_OK


def cmd_schedule(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    command = args.schedule_command or "status"
    if command == "install":
        print(install(paths, config))
    elif command == "status":
        print(schedule_status(paths, config))
    elif command == "print":
        print(print_plan(paths, config))
    elif command == "remove":
        print(remove(paths))
    return EXIT_OK


def cmd_ui(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args, import_legacy=False)
    from .web.app import serve

    serve(paths, config, host=args.host, port=args.port)
    return EXIT_OK


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import run_mcp_server

    paths = AppPaths.create(args.data_dir, import_legacy=False)
    if not paths.config.exists():
        raise CliError(
            f"config.json not found at {paths.config}. Run `js init` first."
        )
    return run_mcp_server(paths)


def cmd_posts(args: argparse.Namespace) -> int:
    from .bridge import BridgeError, apply_classifications, get_pending_posts

    paths, config = _paths_and_config(args, import_legacy=False)
    db = _db(paths)
    command = args.posts_command
    try:
        if command == "pending":
            payload = get_pending_posts(
                paths,
                config,
                db,
                limit=args.limit,
                include_failed=args.include_failed,
                exclude_hashes=args.exclude_hash or [],
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return EXIT_OK
        if command == "apply-classification":
            if not args.stdin:
                raise CliError("pass --stdin with JSON classification results on stdin")
            raw = sys.stdin.read()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise CliError(f"invalid JSON on stdin: {exc}") from exc
            if not isinstance(data, dict):
                raise CliError("stdin payload must be a JSON object")
            if "filter_version" not in data or "results" not in data:
                raise CliError("stdin payload requires `filter_version` and `results`")
            result = apply_classifications(
                paths,
                config,
                db,
                filter_version=data["filter_version"],
                results=data["results"],
                model="cli" if data.get("model") is None else data["model"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return EXIT_OK
    except BridgeError as exc:
        raise CliError(str(exc)) from exc
    raise CliError("unknown posts command")


def cmd_status(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    db = _db(paths)
    try:
        schedule_text = schedule_status(paths, config)
    except (SchedulerError, OSError) as exc:
        schedule_text = f"Schedule: unavailable ({exc})"
    print(render_status(paths, config, db, schedule=schedule_text))
    return EXIT_OK


EPILOG = """\
Typical first run:
  js init                     create .jobscraper/ and the database
  js auth                     link WhatsApp; scan the terminal QR
  js channels                 choose Channels (arrow keys, space, enter)
  js filter set --include "backend,full stack"
  js fetch                    fetch new Posts; classify when configured
  js ui                       open the review page in a browser

Everyday:
  js fetch                    fetch and classify
  js classify                 classify Pending/Failed Posts only
  js status                   counts, runs, Channel progress, errors
  js schedule install         install the fetch schedule (default 15 min)

Data lives in .jobscraper/ in the current folder. Override with
--data-dir PATH or JOBSCRAPER_DATA_DIR.

Run `js COMMAND --help` for one command.
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="js",
        description=(
            "Job Scraper collects Posts from WhatsApp Channels you already "
            "follow, filters them, and shows matches in a local review UI.\n"
            "It is fetch-only: it never sends WhatsApp messages."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="data folder (default: .jobscraper in the current folder)",
    )
    parser.add_argument("--verbose", action="store_true", help="show debug and library logs")
    parser.add_argument("--version", action="version", version=f"js {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    auth = sub.add_parser(
        "auth",
        help="link WhatsApp with a terminal QR (run once)",
        description=(
            "Link this computer as a WhatsApp companion device. Prints a QR "
            "code; scan it from WhatsApp > Linked devices. The saved session "
            "is reused by `js channels` and `js fetch`."
        ),
    )
    auth.set_defaults(func=cmd_auth)

    channels = sub.add_parser(
        "channels",
        help="choose which followed Channels to collect",
        description=(
            "List Channels this WhatsApp account already follows and enable "
            "or disable them. In a terminal this opens a multi-select checkbox: "
            "Up/Down move, Space toggles, A toggles all, I inverts, Enter "
            "saves, Ctrl+C cancels. Only already-followed Channels appear; "
            "this tool cannot add or follow new ones."
        ),
    )
    channels.add_argument("--enable", nargs="+", metavar="INDEX|JID", help="enable these Channels")
    channels.add_argument("--disable", nargs="+", metavar="INDEX|JID", help="disable these Channels")
    channels.add_argument("--all", action="store_true", help="enable every Channel")
    channels.add_argument("--none", action="store_true", help="disable every Channel")
    channels.set_defaults(func=cmd_channels)

    sources_cmd = sub.add_parser(
        "sources",
        help="list or toggle external job Sources (e.g. Wuzzuf)",
        description=(
            "List known external job Sources (such as Wuzzuf) with enabled state, "
            "last fetch time, last error, and observed filter values. Use "
            "`enable` or `disable` to toggle a Source in config.json. "
            "WhatsApp Channels stay under `js channels`."
        ),
    )
    sources_sub = sources_cmd.add_subparsers(
        dest="sources_command", metavar="SUBCOMMAND"
    )
    sources_sub.add_parser(
        "list",
        help="list external Sources and their status",
        description=(
            "Show known external Sources, enabled/disabled state, last fetch "
            "time, last error, and any observed work_roles/career_levels values."
        ),
    )
    sources_enable = sources_sub.add_parser(
        "enable",
        help="enable an external Source in config.json",
        description="Enable an external Source in config.json without modifying other keys.",
    )
    sources_enable.add_argument(
        "name",
        choices=list(EXTERNAL_SOURCES),
        help="external Source name",
    )
    sources_disable = sources_sub.add_parser(
        "disable",
        help="disable an external Source in config.json",
        description="Disable an external Source in config.json without modifying other keys.",
    )
    sources_disable.add_argument(
        "name",
        choices=list(EXTERNAL_SOURCES),
        help="external Source name",
    )
    sources_cmd.set_defaults(func=cmd_sources)

    ai_cmd = sub.add_parser(
        "ai",
        help="interactively choose an AI backend and model",
        description=(
            "Open an interactive picker (with a numbered fallback when stdin/stdout "
            "is not a TTY) to choose between API (OpenAI-compatible) and local CLI "
            "agent presets (`claude`, `codex`, `opencode`, `agy`), discover available "
            "models without burning quota, and store optional API keys in the OS keyring."
        ),
    )
    ai_cmd.set_defaults(func=cmd_ai)

    filt = sub.add_parser(
        "filter",
        help="inspect or change the Filter",
        description=(
            "The Filter decides which Posts become Matched. Keyword mode is "
            "include-only and any-match. AI mode uses a separate prompt and "
            "an OpenAI-compatible endpoint. The two modes are exclusive. "
            "With no subcommand, shows the current Filter."
        ),
    )
    filter_sub = filt.add_subparsers(dest="filter_command", metavar="SUBCOMMAND")
    filter_set = filter_sub.add_parser(
        "set",
        help='set keywords, e.g. --include "backend,full stack"',
        description="Replace the keyword list. Comma-separated; case-insensitive; whole words only.",
    )
    filter_set.add_argument("--include", required=True, help="comma-separated keywords")
    filter_sub.add_parser(
        "edit",
        help="edit the keyword list in your editor",
        description="Open the keyword list in $VISUAL/$EDITOR (Notepad on Windows). One keyword per line.",
    )
    filter_mode = filter_sub.add_parser(
        "mode",
        help="switch between keywords and AI",
        description="Switch the active Filter mode. Keywords are kept when you switch to AI.",
    )
    filter_mode.add_argument(
        "mode",
        choices=["keywords", "ai"],
        help="keywords: include-only any-match; ai: OpenAI-compatible classifier",
    )
    filter_ai = filter_sub.add_parser(
        "ai",
        help="set the AI criteria prompt",
        description="Set the AI mode criteria. Use --prompt TEXT or --edit to open an editor.",
    )
    filter_ai.add_argument("--prompt", help="criteria text")
    filter_ai.add_argument("--edit", action="store_true", help="open the prompt in your editor")
    filter_sub.add_parser(
        "show",
        help="show the current Filter",
        description="Print the active mode, version, keywords or AI prompt, and endpoint.",
    )
    filt.set_defaults(func=cmd_filter)

    config = sub.add_parser(
        "config",
        help="inspect or change config.json",
        description=(
            "config.json is the single source of truth for runtime settings: "
            "fetch interval, classify timing, Filter, AI endpoint, and web bind. "
            "Secrets live in the OS keyring and are never printed. With no "
            "subcommand, explains every setting."
        ),
    )
    config_sub = config.add_subparsers(dest="config_command", metavar="SUBCOMMAND")
    config_sub.add_parser(
        "help",
        help="explain every setting and its options",
        description=(
            "Explain every config.json setting, its allowed values, its "
            "default, and the command that changes it."
        ),
    )
    config_set = config_sub.add_parser(
        "set",
        help="set one dotted setting",
        description=(
            "Set one value. Examples: fetch.interval_minutes, classify.when, "
            "ai.base_url, ai.model, ai.api_key, web.port. Run `js config help` "
            "for every setting and its allowed values."
        ),
    )
    config_set.add_argument("key", help="dotted setting name")
    config_set.add_argument("value", nargs="?", help="value; use '-' to read ai.api_key from stdin")
    config_sub.add_parser(
        "show",
        help="print effective settings as JSON (secrets hidden)",
        description=(
            "Print the effective settings as JSON. Secrets are always hidden. "
            "This does not change any file."
        ),
    )
    config_sub.add_parser(
        "validate",
        help="check config.json",
        description=(
            "Check config.json and report invalid values. This does not change "
            "any file."
        ),
    )
    config_sub.add_parser(
        "edit",
        help="edit config.json in your editor",
        description="Open config.json in $VISUAL/$EDITOR (Notepad on Windows).",
    )
    config_sub.add_parser(
        "path",
        help="print the config file path",
        description="Print the absolute path to config.json and exit.",
    )
    config.set_defaults(func=cmd_config)

    fetch = sub.add_parser(
        "fetch",
        help="fetch new Posts from enabled Sources",
        description=(
            "Fetch new Posts from enabled WhatsApp Channels and external Sources "
            "(such as Wuzzuf). Use --source to run one Source on demand. "
            "Works without a complete Filter: Posts stay Pending. Classification "
            "runs only when classify.when is on_fetch (default) and the Filter is complete."
        ),
    )
    fetch.add_argument(
        "--source",
        choices=["whatsapp", "wuzzuf"],
        default=None,
        help="run only one Source (whatsapp or wuzzuf)",
    )
    fetch.set_defaults(func=cmd_fetch)

    classify = sub.add_parser(
        "classify",
        help="classify Pending and Failed Posts",
        description=(
            "Apply the current Filter to Pending and Failed Posts. Never "
            "connects to WhatsApp. Shows progress while it works and refuses "
            "to run without a complete Filter."
        ),
    )
    classify.set_defaults(func=cmd_classify)

    schedule = sub.add_parser(
        "schedule",
        help="manage the native fetch schedule",
        description=(
            "Install, inspect, print, or remove the OS-level schedule that runs "
            "`js fetch` at fetch.interval_minutes. Changing the interval in "
            "config does not rewrite the OS task until you run install again. "
            "With no subcommand, shows status."
        ),
    )
    schedule_sub = schedule.add_subparsers(dest="schedule_command", metavar="SUBCOMMAND")
    for name, help_text, description in (
        (
            "install",
            "create or update the OS schedule",
            "Create or update the OS schedule for `js fetch` using "
            "fetch.interval_minutes. Existing Posts and config are kept.",
        ),
        (
            "status",
            "show installed interval and command",
            "Show whether the schedule is installed, its interval, its command, "
            "and its last result. This does not change anything.",
        ),
        (
            "print",
            "print the task XML/units without changing anything",
            "Print the Windows task XML or systemd unit and timer without "
            "installing or changing the schedule.",
        ),
        (
            "remove",
            "remove the Job Scraper schedule",
            "Remove the OS schedule. Posts, config, and Channel selection are "
            "kept.",
        ),
    ):
        schedule_sub.add_parser(name, help=help_text, description=description)
    schedule.set_defaults(func=cmd_schedule)

    ui = sub.add_parser(
        "ui",
        help="run the local review UI",
        description=(
            "Serve the review page on 127.0.0.1:8765 by default. Tabs: "
            "Unreviewed, Rejected, Failed, Reviewed. It never classifies and "
            "never connects to WhatsApp. Press Ctrl+C to stop the server."
        ),
    )
    ui.add_argument("--host", help="bind address (default 127.0.0.1)")
    ui.add_argument("--port", type=int, help="port (default 8765)")
    ui.set_defaults(func=cmd_ui)

    mcp = sub.add_parser(
        "mcp",
        help="run the narrow stdio MCP server for interactive classification",
        description=(
            "Serve newline-delimited JSON-RPC 2.0 over stdio exposing only "
            "get_pending_posts and apply_classifications. Never writes logs to stdout."
        ),
    )
    mcp.set_defaults(func=cmd_mcp)

    posts_cmd = sub.add_parser(
        "posts",
        help="read pending Posts or apply validated AI classifications",
        description=(
            "Thin CLI equivalents of the `js mcp` bridge tools for interactive "
            "agents without MCP support."
        ),
    )
    posts_sub = posts_cmd.add_subparsers(dest="posts_command", metavar="SUBCOMMAND")
    posts_pending = posts_sub.add_parser(
        "pending",
        help="list Pending (and optionally Failed) Posts as JSON",
        description="Return filter_version, criteria, counts, and a batch of Posts.",
    )
    posts_pending.add_argument(
        "--json",
        action="store_true",
        help="output JSON (default)",
    )
    posts_pending.add_argument(
        "--limit",
        type=int,
        default=10,
        help="batch size (clamped to 1..50, default 10)",
    )
    posts_pending.add_argument(
        "--include-failed",
        action="store_true",
        help="include Failed Posts alongside Pending Posts",
    )
    posts_pending.add_argument(
        "--exclude-hash",
        action="append",
        metavar="HASH",
        help="exclude a Post hash from this batch (repeatable)",
    )
    posts_apply = posts_sub.add_parser(
        "apply-classification",
        help="apply validated AI classifications from JSON on stdin",
        description=(
            "Apply match/reason classification results using the single-writer "
            "validated transaction under classify.lock."
        ),
    )
    posts_apply.add_argument(
        "--stdin",
        action="store_true",
        help="read JSON payload from stdin",
    )
    posts_cmd.set_defaults(func=cmd_posts)

    status = sub.add_parser(
        "status",
        help="show counts, runs, Channel progress, and errors",
        description="Read-only summary of the database: Pending/matched counts, last fetch and classify runs, Channel cursors, and failures.",
    )
    status.set_defaults(func=cmd_status)

    init = sub.add_parser(
        "init",
        help="create .jobscraper/, config.json, and data.db",
        description="Create the data folder and initialize config.json and data.db. Safe to run repeatedly.",
    )
    init.set_defaults(func=cmd_init)
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "init":
        return cmd_init(args)
    return args.func(args)


def _ensure_console_streams(data_dir: str | None) -> bool:
    """Give pythonw and jsw.exe a writable stdout and stderr.

    Task Scheduler runs windowless launchers without a console, so both streams
    are None and print() or flush() raises. Redirect them to a log file in the
    data directory so scheduled runs can still report progress. Returns True
    when at least one stream had to be redirected.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return False
    root = (
        Path(data_dir).expanduser().resolve()
        if data_dir
        else default_data_root()
    )
    try:
        log_dir = root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stream: TextIO = open(
            log_dir / "console-output.log",
            "a",
            encoding="utf-8",
            errors="replace",
            buffering=1,
        )
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    return True


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    windowless = _ensure_console_streams(args.data_dir)
    if not hasattr(args, "func"):
        parser.print_help()
        return EXIT_OK
    try:
        return _dispatch(args)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except (AIFatalError, CliError, ConfigError, DatabaseError, SchedulerError, WhatsAppError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception:
        if not windowless:
            raise
        import traceback

        traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
