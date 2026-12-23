"""PySide6 Desktop application entry point, bootstrapper, and --smoke-test."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ..config import Config, ConfigError, load_config, save_config
from ..db import SCHEMA_VERSION, Database
from ..paths import AppPaths, is_data_dir_writable, setup_logging
from ..secrets import get_or_create_instance_id
from .i18n import TRANSLATIONS, Translator


@dataclass
class AppContext:
    """Shared runtime context passed to the shell and all Wave 3 screens."""

    paths: AppPaths
    config: Config
    db: Database
    translator: Translator
    theme_mode: str = "system"
    read_only: bool = False
    is_fresh_instance: bool = False

    def save_config(self) -> None:
        if self.read_only:
            return
        save_config(self.paths, self.config)


def bootstrap_context(
    data_dir: str | Path | None = None,
    *,
    configure_logging: bool = False,
) -> AppContext:
    """Resolve portable data directory, auto-initialize if missing, and open DB v3."""
    paths = AppPaths.create(data_dir, import_legacy=False)
    if data_dir is None and not os.environ.get("JOBSCRAPER_DATA_DIR") and paths.config.is_file():
        try:
            default_cfg = load_config(paths, create=False)
        except (ConfigError, OSError):
            default_cfg = None
        if default_cfg is not None:
            override_dir = str(default_cfg.desktop.data_dir or "").strip()
            if override_dir:
                target = Path(override_dir).expanduser().resolve()
                if target != paths.root:
                    paths = AppPaths.create(target, import_legacy=False)
    writable = is_data_dir_writable(paths.root)
    has_config = paths.config.exists()
    has_db = paths.data_db.exists()
    is_fresh = not has_config and not has_db

    if not writable:
        config = Config()
        db = Database(":memory:")
        db.initialize()
        return AppContext(
            paths=paths,
            config=config,
            db=db,
            translator=Translator(config.desktop.language),
            theme_mode=config.desktop.theme,
            read_only=True,
            is_fresh_instance=is_fresh,
        )

    paths.ensure()
    get_or_create_instance_id(paths)
    if configure_logging:
        setup_logging(paths)
    config = load_config(paths, create=True)
    db = Database(paths.data_db)
    db.initialize()
    return AppContext(
        paths=paths,
        config=config,
        db=db,
        translator=Translator(config.desktop.language),
        theme_mode=config.desktop.theme,
        read_only=False,
        is_fresh_instance=is_fresh,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="js-desktop",
        description="Job Scraper portable PySide6 Desktop application",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Explicit .jobscraper data directory override",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Verify Qt shell, themes, i18n, and DB v3 init headlessly and exit",
    )
    parser.add_argument(
        "--no-onboarding",
        action="store_true",
        help="Skip the first-run Onboarding Wizard on fresh instances",
    )
    return parser


def _ensure_qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(True)
    return app


def run_smoke_test(data_dir: str | Path | None = None) -> int:
    """Headless verification check used by CI release builds and local dev."""
    from .theme import build_qss, ensure_icon_assets, resolve_theme
    from .window import DesktopMainWindow

    app = _ensure_qapp()
    temp_holder: tempfile.TemporaryDirectory[str] | None = None
    target: Path
    if data_dir is not None:
        target = Path(data_dir)
    else:
        temp_holder = tempfile.TemporaryDirectory(prefix="jobscraper-smoke-")
        target = Path(temp_holder.name) / ".jobscraper"

    try:
        ctx = bootstrap_context(target, configure_logging=False)
        with ctx.db.connection() as conn:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != SCHEMA_VERSION:
            print(f"SMOKE FAIL: expected DB v{SCHEMA_VERSION}, got v{version}", file=sys.stderr)
            return 1

        if set(TRANSLATIONS["en"]) != set(TRANSLATIONS["ar"]):
            print("SMOKE FAIL: EN/AR catalog mismatch", file=sys.stderr)
            return 1

        for mode in ("system", "dark", "light"):
            tokens = resolve_theme(mode, rtl=(mode == "light"))
            icons = ensure_icon_assets(tokens)
            qss = build_qss(tokens, icons)
            if not qss or "QScrollBar::handle:vertical" not in qss:
                print(f"SMOKE FAIL: invalid QSS for theme {mode}", file=sys.stderr)
                return 1

        from ..scheduler import ScheduleStatus

        win = DesktopMainWindow(ctx, poll_locks=False)
        win.mount_default_views(
            scheduler_ops={
                "get_status": lambda _p, c: ScheduleStatus(
                    installed=False,
                    platform="smoke",
                    config_interval_minutes=c.fetch_interval_minutes,
                )
            }
        )
        win.resize(1180, 720)
        win.show()
        app.processEvents()
        for key in ("workspace", "sources", "agents", "runs", "settings"):
            win.show_screen(key)
            app.processEvents()
        win.show_screen("workspace")
        win.resize(640, 360)
        app.processEvents()
        win.apply_preferences(theme="light", language="ar", persist=False)
        app.processEvents()
        win.close()
        app.processEvents()
        print(
            f"SMOKE OK: db=v{version} themes=system/dark/light "
            f"i18n={len(TRANSLATIONS['en'])} keys"
        )
        return 0
    finally:
        if temp_holder is not None:
            temp_holder.cleanup()


def reopen_context(
    ctx: AppContext,
    new_dir: str | Path,
    *,
    configure_logging: bool = False,
) -> AppContext:
    """Switch ``ctx`` in-place to ``new_dir`` so all mounted views follow the new folder."""
    reopened = bootstrap_context(new_dir, configure_logging=configure_logging)
    ctx.paths = reopened.paths
    ctx.config = reopened.config
    ctx.db = reopened.db
    ctx.read_only = reopened.read_only
    ctx.is_fresh_instance = reopened.is_fresh_instance
    ctx.theme_mode = reopened.theme_mode
    return ctx


def _apply_onboarding_choices(ctx: AppContext, choices: dict) -> None:
    new_dir_str = str(choices.get("data_dir") or "").strip()
    target_path = Path(new_dir_str).expanduser().resolve() if new_dir_str else ctx.paths.root
    if new_dir_str and target_path != ctx.paths.root:
        if not ctx.read_only:
            ctx.config.desktop.data_dir = new_dir_str
            ctx.save_config()
        reopen_context(ctx, new_dir_str, configure_logging=False)
    ctx.config.wuzzuf.enabled = bool(choices.get("wuzzuf_enabled", False))
    filter_choice = choices.get("filter_mode", "keywords")
    if filter_choice == "keywords":
        ctx.config.filter_mode = "keywords"
    elif filter_choice == "ai_api":
        ctx.config.filter_mode = "ai"
        ctx.config.ai_backend = "api"
    elif filter_choice == "ai_cli":
        ctx.config.filter_mode = "ai"
        if ctx.config.ai_backend == "api":
            ctx.config.ai_backend = "claude"
        ctx.config.classify_when = "manual"
    ctx.save_config()


def _open_onboarding_qr(ctx: AppContext, parent) -> int:
    from .qr_dialog import QRLinkDialog

    return int(QRLinkDialog(ctx, parent=parent).exec())


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.smoke_test:
        return run_smoke_test(args.data_dir)

    from .dialogs import OnboardingDialog
    from .window import DesktopMainWindow

    app = _ensure_qapp()
    ctx = bootstrap_context(args.data_dir, configure_logging=True)
    window = DesktopMainWindow(ctx)
    window.mount_default_views()
    window.resize(1180, 720)
    window.showMaximized()

    if ctx.is_fresh_instance and not ctx.read_only and not args.no_onboarding:
        wizard = OnboardingDialog(
            window,
            ctx,
            on_open_qr=lambda dlg: _open_onboarding_qr(ctx, dlg),
        )
        if wizard.exec():
            _apply_onboarding_choices(ctx, wizard.result_choices())
            window.set_read_only_warning(ctx.read_only)
            window.apply_preferences(
                theme=ctx.config.desktop.theme,
                language=ctx.config.desktop.language,
                persist=False,
            )
            window.refresh_all_views()
            window.check_locks()

    return app.exec()
