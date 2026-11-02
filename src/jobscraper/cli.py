"""`js` command line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from filelock import FileLock, Timeout as FileLockTimeout

from . import __version__
from .config import (
    Config,
    ConfigError,
    edit_config_file,
    edit_text_in_editor,
    effective_keywords,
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
from .paths import AppPaths, setup_logging
from .scheduler import SchedulerError, install, print_plan, remove, status as schedule_status
from .status import render_status

EXIT_OK = 0
EXIT_ERROR = 1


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


def _paths_and_config(args: argparse.Namespace, *, create: bool = False) -> tuple[AppPaths, Config]:
    paths = AppPaths.create(args.data_dir).ensure()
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
    print(
        f"Fetch: {result.channels_ok}/{result.channels_total} Channels ok, "
        f"{result.channels_failed} failed, {result.new_posts} new Posts."
    )
    if result.message:
        print(result.message)
    for error in result.errors:
        print(f"  Channel error: {error}")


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

    for index, channel in enumerate(channels, 1):
        print(_channel_line(index, channel))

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
            print(
                "Toggle with numbers: comma-separated. Prefix a number with '-' to disable."
            )
            raw = input("Channels to toggle (Enter keeps current): ").strip()
            for token in raw.replace(",", " ").split():
                disable = token.startswith(("-", "!"))
                value = token[1:] if disable else token
                channel = _resolve_channel(channels, value)
                changed += int(db.set_channel_enabled(channel["jid"], not disable))

    print(f"Saved. {changed} Channel selection(s) changed.")
    for index, channel in enumerate(db.list_channels(), 1):
        print(_channel_line(index, channel))
    return EXIT_OK


def cmd_filter(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    if args.filter_command == "set":
        if not args.include.strip():
            raise CliError("keyword list is empty")
        set_filter_keywords(
            config, [part.strip() for part in args.include.split(",") if part.strip()]
        )
        save_config(paths, config)
        print(f"Saved {len(effective_keywords(config))} keyword(s).")
        if config.filter_mode == "ai":
            print("Filter mode is still AI. Run `js filter mode keywords` to use them.")
    elif args.filter_command == "edit":
        text = edit_text_in_editor("\n".join(config.filter_keywords) + "\n")
        keywords = [line.strip() for line in text.splitlines() if line.strip()]
        if not keywords:
            raise CliError("keyword list is empty; the old Filter was kept")
        set_filter_keywords(config, keywords)
        save_config(paths, config)
        print(f"Saved {len(effective_keywords(config))} keyword(s).")
    elif args.filter_command == "mode":
        set_filter_mode(config, args.mode)
        save_config(paths, config)
        print(f"Filter mode: {config.filter_mode}")
        if config.filter_mode == "ai" and config.classify_when == "on_fetch":
            print(
                "AI mode is active. classify.when = on_fetch, so every fetch will "
                "call the AI model.\nFor a local model or cost control, run:\n"
                "  js config set classify.when manual\n  js classify"
            )
    elif args.filter_command == "ai":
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
    elif args.filter_command == "show":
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
            print(f"AI endpoint: {config.ai_base_url or '(not configured)'}")
            print(f"AI model: {config.ai_model or '(not configured)'}")
    return EXIT_OK


def cmd_config(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args, create=True)
    if args.config_command == "show":
        print(json.dumps(config.to_dict(), ensure_ascii=False, indent=2))
        return EXIT_OK
    if args.config_command == "path":
        print(paths.config)
        return EXIT_OK
    if args.config_command == "validate":
        validate_config(config, require_filter=False)
        print("config.json is valid.")
        return EXIT_OK
    if args.config_command == "edit":
        edit_config_file(paths)
        print(f"Saved {paths.config}")
        return EXIT_OK
    if args.config_command == "set":
        key = args.key.strip()
        value = args.value
        if key == "ai.api_key":
            if value is None or value == "-":
                value = sys.stdin.read().strip()
            if not value:
                value = os.environ.get("JOBSCRAPER_AI_API_KEY", "").strip()
            if not value:
                raise CliError("API key is empty; not saved")
            save_api_key(paths, value)
            print("Saved AI API key to secrets.json.")
            return EXIT_OK
        if value is None:
            raise CliError("a value is required")
        set_config_value(config, key, value)
        save_config(paths, config)
        print(f"Set {key}.")
        if key == "fetch.interval_minutes":
            print("Schedule changed in config. Run `js schedule install` to apply it.")
        return EXIT_OK
    raise CliError("unknown config command")


def _filter_ready(config: Config) -> bool:
    if config.filter_mode == "keywords":
        return bool(effective_keywords(config))
    return bool(
        config.filter_ai_prompt.strip()
        and config.ai_base_url.strip()
        and config.ai_model.strip()
    )


def cmd_fetch(args: argparse.Namespace) -> int:
    from .classify import run_classify
    from .fetch import run_fetch

    paths, config = _paths_and_config(args)
    db = _db(paths)
    try:
        result = run_fetch(paths, config, db)
    except FetchLocked as exc:
        raise CliError(str(exc)) from exc
    _print_fetch_result(result)
    if result.skipped or result.channels_total == 0:
        return EXIT_OK

    if not _filter_ready(config):
        print("Warning: no complete Filter is configured; new Posts stay Pending.")
        print("Configure a Filter, then run `js classify`.")
        if config.classify_when != "on_fetch":
            print("Classification: manual. Run `js classify` when ready.")
        return EXIT_OK
    if config.classify_when != "on_fetch":
        print("Classification: manual. Run `js classify` when ready.")
        return EXIT_OK
    try:
        classified = run_classify(paths, config, db)
    except ConfigError as exc:
        print(f"Classification skipped: {exc}")
        print("Fetch completed; Posts remain Pending.")
        return EXIT_OK
    print(classified.message)
    return EXIT_OK


def cmd_classify(args: argparse.Namespace) -> int:
    from .classify import run_classify

    paths, config = _paths_and_config(args)
    db = _db(paths)
    result: ClassifyResult = run_classify(paths, config, db)
    print(result.message)
    return EXIT_OK


def cmd_schedule(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    if args.schedule_command == "install":
        print(install(paths, config))
    elif args.schedule_command == "status":
        print(schedule_status(paths, config))
    elif args.schedule_command == "print":
        print(print_plan(paths, config))
    elif args.schedule_command == "remove":
        print(remove(paths))
    return EXIT_OK


def cmd_ui(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    from .web.app import serve

    serve(paths, config, host=args.host, port=args.port)
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    paths, config = _paths_and_config(args)
    db = _db(paths)
    print(render_status(paths, config, db))
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="js", description="Job Scraper")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="override the per-user data directory (also JOBSCRAPER_DATA_DIR)",
    )
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--version", action="version", version=f"js {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    auth = sub.add_parser("auth", help="link WhatsApp with a terminal QR")
    auth.set_defaults(func=cmd_auth)

    channels = sub.add_parser("channels", help="list and enable followed Channels")
    channels.add_argument("--enable", nargs="+", metavar="INDEX|JID")
    channels.add_argument("--disable", nargs="+", metavar="INDEX|JID")
    channels.add_argument("--all", action="store_true", help="enable every Channel")
    channels.add_argument("--none", action="store_true", help="disable every Channel")
    channels.set_defaults(func=cmd_channels)

    filt = sub.add_parser("filter", help="inspect or change the Filter")
    filter_sub = filt.add_subparsers(dest="filter_command", required=True)
    filter_set = filter_sub.add_parser("set", help="set keywords from a comma list")
    filter_set.add_argument("--include", required=True)
    filter_sub.add_parser("edit", help="edit keywords in $VISUAL/$EDITOR")
    filter_mode = filter_sub.add_parser("mode", help="switch keyword or AI mode")
    filter_mode.add_argument("mode", choices=["keywords", "ai"])
    filter_ai = filter_sub.add_parser("ai", help="set the AI criteria")
    filter_ai.add_argument("--prompt")
    filter_ai.add_argument("--edit", action="store_true")
    filter_sub.add_parser("show", help="show the current Filter")
    filt.set_defaults(func=cmd_filter)

    config = sub.add_parser("config", help="inspect or change config.json")
    config_sub = config.add_subparsers(dest="config_command", required=True)
    config_set = config_sub.add_parser("set", help="set one dotted setting")
    config_set.add_argument("key")
    config_set.add_argument("value", nargs="?")
    config_sub.add_parser("show", help="print config.json without secrets")
    config_sub.add_parser("validate", help="validate config.json")
    config_sub.add_parser("edit", help="edit config.json in $VISUAL/$EDITOR")
    config_sub.add_parser("path", help="print the config path")
    config.set_defaults(func=cmd_config)

    fetch = sub.add_parser("fetch", help="fetch new Channel Posts")
    fetch.set_defaults(func=cmd_fetch)

    classify = sub.add_parser("classify", help="classify Pending and Failed Posts")
    classify.set_defaults(func=cmd_classify)

    schedule = sub.add_parser("schedule", help="manage the native fetch schedule")
    schedule_sub = schedule.add_subparsers(dest="schedule_command", required=True)
    for name, help_text in (
        ("install", "create or update the OS schedule"),
        ("status", "show whether the schedule is installed"),
        ("print", "print the schedule commands without changing anything"),
        ("remove", "remove the Job Scraper schedule"),
    ):
        schedule_sub.add_parser(name, help=help_text)
    schedule.set_defaults(func=cmd_schedule)

    ui = sub.add_parser("ui", help="run the local review UI")
    ui.add_argument("--host")
    ui.add_argument("--port", type=int)
    ui.set_defaults(func=cmd_ui)

    status = sub.add_parser("status", help="show counts, runs, and Channel state")
    status.set_defaults(func=cmd_status)

    init = sub.add_parser("init", help="create config.json and data.db")
    init.set_defaults(func=cmd_init)
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "init":
        return cmd_init(args)
    return args.func(args)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return EXIT_OK
    try:
        return _dispatch(args)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except (CliError, ConfigError, DatabaseError, SchedulerError, WhatsAppError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
