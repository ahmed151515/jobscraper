"""Offscreen Qt tests for ApiKeyDialog and AgentsFilterView (Ticket 08)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402

from jobscraper.config import load_config, save_config  # noqa: E402
from jobscraper.desktop.app import AppContext, bootstrap_context  # noqa: E402
from jobscraper.desktop.i18n import Translator  # noqa: E402
from jobscraper.desktop.workers import WorkerRunner  # noqa: E402


class FakeKeyring:
    """In-memory OS keyring backend matching secrets.KeyringBackend."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


@pytest.fixture
def ctx(tmp_path: Path) -> AppContext:
    data_dir = tmp_path / ".jobscraper"
    return bootstrap_context(data_dir, configure_logging=False)


def _wait_until(qapp: QApplication, predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate(), "Timed out waiting for async UI condition"


# ---------------------------------------------------------------------------
# Slice 1: ApiKeyDialog
# ---------------------------------------------------------------------------

def test_api_key_dialog_keyring_lifecycle_and_no_echo(qapp, ctx: AppContext, monkeypatch):
    from jobscraper.desktop.api_key_dialog import ApiKeyDialog

    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    fake = FakeKeyring()
    dlg = ApiKeyDialog(ctx, keyring_ops=fake)

    assert dlg.key_input.echoMode() == QLineEdit.EchoMode.Password
    assert dlg.source_status() == "none"
    assert dlg.legacy_warn_frame.isHidden()

    secret = "sk-super-secret-value-98765"
    dlg.key_input.setText(secret)
    dlg.save_btn.click()
    qapp.processEvents()

    assert dlg.source_status() == "keyring"
    assert dlg.key_input.text() == ""
    # Secret must never be echoed anywhere in visible dialog text
    assert secret not in dlg.status_label.text()
    assert secret not in dlg.feedback_label.text()
    # Stored under instance_id-scoped service
    instance_id = ctx.paths.instance_id.read_text(encoding="utf-8").strip()
    assert (f"jobscraper:{instance_id}", "ai_api_key") in fake.store

    dlg.clear_btn.click()
    qapp.processEvents()
    assert dlg.source_status() == "none"
    assert not fake.store


def test_api_key_dialog_env_override_and_legacy_secrets_warning(qapp, ctx: AppContext, monkeypatch):
    from jobscraper.desktop.api_key_dialog import ApiKeyDialog

    env_secret = "sk-env-override-secret"
    monkeypatch.setenv("JOBSCRAPER_AI_API_KEY", env_secret)
    ctx.paths.secrets.write_text(
        json.dumps({"ai_api_key": "sk-legacy-plaintext"}),
        encoding="utf-8",
    )
    fake = FakeKeyring()
    dlg = ApiKeyDialog(ctx, keyring_ops=fake)

    assert dlg.source_status() == "environment"
    assert "JOBSCRAPER_AI_API_KEY" in dlg.status_label.text()
    assert env_secret not in dlg.status_label.text()
    assert not dlg.legacy_warn_frame.isHidden()
    assert "secrets.json" in dlg.legacy_warn_label.text()
    assert "sk-legacy-plaintext" not in dlg.legacy_warn_label.text()


# ---------------------------------------------------------------------------
# Slice 2: Mode exclusivity & preserving inactive stored values
# ---------------------------------------------------------------------------

def _make_picker_ops(
    *,
    binaries: dict[str, Path | None] | None = None,
    models: dict[str, list[str]] | None = None,
    test_results: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    bin_map = binaries or {}
    model_map = models or {}
    test_map = test_results or {}

    def resolve_binary(backend: str, binary_path: str = "") -> Path | None:
        return bin_map.get(backend)

    def discover_models(
        backend: str,
        *,
        base_url: str = "",
        api_key: str = "",
        binary_path: str = "",
        binary: Path | None = None,
        timeout: float = 10.0,
    ) -> list[str]:
        return list(model_map.get(backend, []))

    def test_connection(
        backend: str,
        *,
        base_url: str = "",
        api_key: str = "",
        binary_path: str = "",
        binary: Path | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        if backend in test_map:
            return dict(test_map[backend])
        if backend == "api":
            return {"ok": True, "url": base_url.rstrip("/") + "/models", "models": list(model_map.get("api", [])), "error": ""}
        found = bin_map.get(backend)
        if found is None:
            return {"ok": False, "path": "", "version": "", "error": "not found"}
        return {"ok": True, "path": str(found), "version": "1.2.3", "error": ""}

    return {
        "resolve_binary": resolve_binary,
        "discover_models": discover_models,
        "test_connection": test_connection,
    }


def test_agents_view_mode_exclusivity_preserves_inactive_config(qapp, ctx: AppContext):
    from jobscraper.desktop.views.agents import AgentsFilterView

    ctx.config.filter_mode = "keywords"
    ctx.config.filter_keywords = ["python", "fastapi"]
    ctx.config.filter_ai_prompt = "Look for senior backend roles."
    ctx.config.filter_fingerprint = ctx.config.current_filter_fingerprint()
    save_config(ctx.paths, ctx.config)

    runner = WorkerRunner()
    try:
        view = AgentsFilterView(ctx, runner=runner, picker_ops=_make_picker_ops(), keyring_ops=FakeKeyring())
        qapp.processEvents()

        # Keyword mode active: keywords section visible, AI section hidden
        assert view.mode_keywords_radio.isChecked()
        assert not view.keywords_section.isHidden()
        assert view.ai_section.isHidden()

        # No exclude keywords editor exists
        assert not hasattr(view, "exclude_keywords_edit")

        # Edit keywords and save while AI mode is inactive
        view.keywords_edit.setPlainText("python, golang")
        view.save()
        reloaded = load_config(ctx.paths, detect_manual_changes=False)
        assert reloaded.filter_mode == "keywords"
        assert reloaded.filter_keywords == ["python", "golang"]
        assert reloaded.filter_ai_prompt == "Look for senior backend roles."

        # Switch to AI mode: AI section visible, keywords section hidden
        view.mode_ai_radio.setChecked(True)
        qapp.processEvents()
        assert not view.ai_section.isHidden()
        assert view.keywords_section.isHidden()

        # Edit AI prompt and save while keyword mode is inactive
        view.prompt_edit.setPlainText("Full CV criteria here.")
        view.save()
        reloaded2 = load_config(ctx.paths, detect_manual_changes=False)
        assert reloaded2.filter_mode == "ai"
        assert reloaded2.filter_ai_prompt == "Full CV criteria here."
        assert reloaded2.filter_keywords == ["python", "golang"]
    finally:
        runner.shutdown()


# ---------------------------------------------------------------------------
# Slice 3: Globals, backend cards, isolation badges & quota-burn protection
# ---------------------------------------------------------------------------

def test_agents_view_backend_cards_badges_and_quota_protection(qapp, ctx: AppContext):
    from jobscraper.desktop.views.agents import AgentsFilterView

    ctx.config.filter_mode = "ai"
    ctx.config.ai_backend = "api"
    ctx.config.ai_base_url = "http://127.0.0.1:11434/v1"
    ctx.config.ai_model = "qwen2.5:7b"
    ctx.config.classify_when = "on_fetch"
    ctx.config.filter_fingerprint = ctx.config.current_filter_fingerprint()
    save_config(ctx.paths, ctx.config)

    ops = _make_picker_ops(
        binaries={"claude": Path("/usr/bin/claude"), "codex": None, "opencode": Path("/usr/bin/opencode"), "agy": None},
    )
    runner = WorkerRunner()
    try:
        view = AgentsFilterView(ctx, runner=runner, picker_ops=ops, keyring_ops=FakeKeyring())
        qapp.processEvents()

        # Global spinbox ranges match spec
        assert view.batch_spin.minimum() == 1
        assert view.batch_spin.maximum() == 50
        assert view.timeout_spin.minimum() == 5
        assert view.timeout_spin.maximum() == 600

        # All 5 backend cards present with honest isolation & availability badges
        assert set(view.backend_cards) == {"api", "claude", "codex", "opencode", "agy"}
        assert view.backend_cards["api"].property("active") == "true"
        assert view.backend_cards["claude"].property("active") == "false"

        assert view.backend_cards["api"].availability_badge.text() == "Configured"
        assert view.backend_cards["claude"].availability_badge.text() == "CLI Ready"
        assert view.backend_cards["codex"].availability_badge.text() == "Not Found"

        assert view.backend_cards["api"].isolation_badge is None
        assert view.backend_cards["claude"].isolation_badge is None
        assert view.backend_cards["codex"].isolation_badge is None
        assert view.backend_cards["opencode"].isolation_badge is not None
        assert view.backend_cards["opencode"].isolation_badge.text() == "No Windows sandbox"
        assert view.backend_cards["agy"].isolation_badge is None

        # Explicitly selecting a CLI backend while on_fetch triggers quota-burn protection
        assert view.when_combo.currentData() == "on_fetch"
        assert view.quota_warn_banner.isHidden()

        view.backend_cards["claude"].clicked.emit("claude")
        qapp.processEvents()

        assert view.active_backend() == "claude"
        assert view.backend_cards["claude"].property("active") == "true"
        assert view.backend_cards["api"].property("active") == "false"
        assert view.when_combo.currentData() == "manual"
        assert not view.quota_warn_banner.isHidden()
        assert "claude" in view.quota_warn_label.text()

        # CLI fields shown, API-only fields hidden
        assert not view.binary_path_edit.isHidden()
        assert view.base_url_edit.isHidden()
        assert view.set_key_btn.isHidden()

        # No inline stylesheet on scroll-area inner widget or section frames
        assert view._inner.styleSheet() == ""
        for card in view.backend_cards.values():
            assert card.styleSheet() == ""
    finally:
        runner.shutdown()


# ---------------------------------------------------------------------------
# Slice 4: Async model picker fallback, binary browse & zero-quota Test Connection
# ---------------------------------------------------------------------------

def test_agents_view_async_model_picker_and_fallback(qapp, ctx: AppContext):
    from jobscraper.desktop.views.agents import AgentsFilterView

    ctx.config.filter_mode = "ai"
    ctx.config.ai_backend = "claude"
    ctx.config.ai_model = ""
    save_config(ctx.paths, ctx.config)

    ops = _make_picker_ops(
        binaries={"claude": Path("/usr/bin/claude"), "codex": Path("/usr/bin/codex")},
        models={"claude": ["sonnet", "opus", "haiku"], "codex": []},
    )
    runner = WorkerRunner()
    try:
        view = AgentsFilterView(ctx, runner=runner, picker_ops=ops, keyring_ops=FakeKeyring())
        _wait_until(qapp, lambda: view.model_combo.count() >= 4)

        items = [view.model_combo.itemText(i) for i in range(view.model_combo.count())]
        assert items == ["(default)", "sonnet", "opus", "haiku"]
        assert view.selected_model() == ""  # (default) maps to empty string

        # Switch to codex which returns empty list -> shows fallback & still editable
        view.select_backend("codex", user_initiated=True)
        _wait_until(qapp, lambda: "manually" in view.model_status_lbl.text().lower())
        assert view.model_combo.isEditable()
        assert view.model_combo.itemText(0) == "(default)"

        view.model_combo.setEditText("custom-codex-model")
        assert view.selected_model() == "custom-codex-model"
    finally:
        runner.shutdown()


def test_agents_view_binary_browse_and_test_connection(qapp, ctx: AppContext, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from jobscraper.desktop.views.agents import AgentsFilterView

    ctx.config.filter_mode = "ai"
    ctx.config.ai_backend = "api"
    ctx.config.ai_base_url = "http://127.0.0.1:11434/v1"
    ctx.config.ai_model = "llama3"
    save_config(ctx.paths, ctx.config)

    ops = _make_picker_ops(
        binaries={"claude": Path("/opt/bin/claude")},
        models={"api": ["llama3", "qwen2.5"]},
        test_results={
            "api": {"ok": True, "url": "http://127.0.0.1:11434/v1/models", "models": ["llama3", "qwen2.5"], "error": ""},
            "claude": {"ok": True, "path": "/opt/bin/claude", "version": "claude 2.0.1", "error": ""},
            "codex": {"ok": False, "path": "", "version": "", "error": "not found"},
        },
    )
    runner = WorkerRunner()
    try:
        view = AgentsFilterView(ctx, runner=runner, picker_ops=ops, keyring_ops=FakeKeyring())
        qapp.processEvents()

        # Test API connection
        view.test_connection_async()
        _wait_until(qapp, lambda: "2 model(s)" in view.test_status_lbl.text())
        assert view.test_conn_btn.isEnabled()

        # Switch to claude, browse binary_path, test CLI --version
        view.select_backend("claude", user_initiated=True)
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            staticmethod(lambda *a, **kw: ("/opt/bin/claude", "")),
        )
        view.browse_binary_btn.click()
        assert view.binary_path_edit.text() == "/opt/bin/claude"

        view.test_connection_async()
        _wait_until(qapp, lambda: "claude 2.0.1" in view.test_status_lbl.text())

        # Missing CLI binary reports clear error
        view.select_backend("codex", user_initiated=True)
        view.test_connection_async()
        _wait_until(qapp, lambda: "not found" in view.test_status_lbl.text().lower())
    finally:
        runner.shutdown()


# ---------------------------------------------------------------------------
# Slice 5: Untruncated prompt, filter_version bump, legacy banner & RTL
# ---------------------------------------------------------------------------

def test_agents_view_untruncated_prompt_and_filter_version_bump(qapp, ctx: AppContext):
    from jobscraper.desktop.views.agents import AgentsFilterView

    ctx.config.filter_mode = "ai"
    ctx.config.filter_ai_prompt = "Initial criteria"
    ctx.config.filter_version = 1
    ctx.config.filter_fingerprint = ctx.config.current_filter_fingerprint()
    save_config(ctx.paths, ctx.config)

    saved_calls = 0

    def on_saved() -> None:
        nonlocal saved_calls
        saved_calls += 1

    runner = WorkerRunner()
    try:
        view = AgentsFilterView(
            ctx,
            runner=runner,
            picker_ops=_make_picker_ops(),
            keyring_ops=FakeKeyring(),
            on_saved=on_saved,
        )
        qapp.processEvents()

        # Prompt note explicitly states zero truncation
        assert "full job post" in view.prompt_note_lbl.text().lower()
        assert "full prompt" in view.prompt_note_lbl.text().lower()
        assert "v1" in view.version_badge.text()

        # Saving unchanged values or only non-filter settings does NOT bump filter_version
        view.batch_spin.setValue(25)
        view.timeout_spin.setValue(240)
        assert view.save()
        reloaded = load_config(ctx.paths, detect_manual_changes=False)
        assert reloaded.filter_version == 1
        assert reloaded.ai_batch_size == 25
        assert reloaded.ai_timeout_seconds == 240
        assert "v1" in view.version_badge.text()
        assert saved_calls == 1

        # Saving a long untruncated prompt (> 3000 chars) preserves all text and bumps version to v2
        long_prompt = "Requirements:\n" + ("Python FastAPI PostgreSQL Docker " * 120) + "END_MARKER"
        assert len(long_prompt) > 3000
        view.prompt_edit.setPlainText(long_prompt)
        assert view.save()

        reloaded2 = load_config(ctx.paths, detect_manual_changes=False)
        assert reloaded2.filter_ai_prompt == long_prompt.strip()
        assert "END_MARKER" in reloaded2.filter_ai_prompt
        assert reloaded2.filter_version == 2
        assert "v2" in view.version_badge.text()
        assert saved_calls == 2

        # Saving again without further Filter changes keeps v2
        assert view.save()
        reloaded3 = load_config(ctx.paths, detect_manual_changes=False)
        assert reloaded3.filter_version == 2
        assert saved_calls == 3
    finally:
        runner.shutdown()


def test_agents_view_legacy_banner_and_arabic_rtl_retranslate(qapp, ctx: AppContext):
    from jobscraper.desktop.views.agents import AgentsFilterView

    ctx.paths.secrets.write_text(
        json.dumps({"ai_api_key": "sk-legacy-hidden"}),
        encoding="utf-8",
    )
    runner = WorkerRunner()
    try:
        view = AgentsFilterView(ctx, runner=runner, picker_ops=_make_picker_ops(), keyring_ops=FakeKeyring())
        qapp.processEvents()

        assert not view.legacy_banner.isHidden()
        assert "sk-legacy-hidden" not in view.legacy_label.text()

        view.prompt_edit.setPlainText("Keep my draft")
        ar = Translator("ar")
        view.retranslate_ui(ar)
        qapp.processEvents()

        assert view.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert view.heading_lbl.text() == ar.tr("ag_heading")
        assert view.prompt_edit.toPlainText() == "Keep my draft"
    finally:
        runner.shutdown()

