from __future__ import annotations

import argparse
import io

from jobscraper.cli import build_parser, main
from jobscraper.config import get_api_key, save_config
from jobscraper.models import FetchResult
from jobscraper.paths import default_data_root


def test_main_redirects_missing_streams_to_a_log(app_paths, monkeypatch):
    from jobscraper import cli as cli_module

    monkeypatch.setattr(cli_module.sys, "stdout", None)
    monkeypatch.setattr(cli_module.sys, "stderr", None)

    code = cli_module.main(["--data-dir", str(app_paths.root), "config"])

    cli_module.sys.stdout.flush()
    log = app_paths.root / "logs" / "console-output.log"
    assert code == 0
    assert "How to edit" in log.read_text(encoding="utf-8")


def test_main_logs_unexpected_exception_when_streams_missing(
    app_paths, monkeypatch
):
    from jobscraper import cli as cli_module

    monkeypatch.setattr(cli_module.sys, "stdout", None)
    monkeypatch.setattr(cli_module.sys, "stderr", None)

    def boom(_args):
        raise RuntimeError("unexpected boom")

    monkeypatch.setattr(cli_module, "_dispatch", boom)

    code = cli_module.main(["--data-dir", str(app_paths.root), "status"])

    cli_module.sys.stderr.flush()
    log = app_paths.root / "logs" / "console-output.log"
    assert code == 1
    assert "RuntimeError: unexpected boom" in log.read_text(encoding="utf-8")


def test_default_data_root_is_project_local(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBSCRAPER_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert default_data_root() == (tmp_path / ".jobscraper").resolve()


def test_no_command_prints_full_help(capsys):
    code = main([])
    out = capsys.readouterr().out
    assert code == 0
    assert "Typical first run" in out
    assert "js fetch" in out
    assert "Data lives in .jobscraper/" in out


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    action = next(
        (item for item in parser._actions if isinstance(item, argparse._SubParsersAction)),
        None,
    )
    return action.choices if action else {}


def test_every_subcommand_has_a_description():
    missing: list[str] = []
    for name, subparser in _subcommands(build_parser()).items():
        if not subparser.description:
            missing.append(name)
        for child_name, child in _subcommands(subparser).items():
            if not child.description:
                missing.append(f"{name} {child_name}")
    assert missing == []


def test_ui_does_not_import_legacy(tmp_path, monkeypatch):
    from jobscraper import paths as paths_module
    from jobscraper.config import load_config

    project = tmp_path / "project"
    project.mkdir()
    (project / ".git").mkdir()
    paths = paths_module.AppPaths.create(project / ".jobscraper").ensure()
    load_config(paths, create=True)

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "whatsapp-session.db").write_bytes(b"session")
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    def fail(*args, **kwargs):
        raise AssertionError("ui started a subprocess")

    monkeypatch.setattr(paths_module.subprocess, "run", fail)
    served = []
    monkeypatch.setattr(
        "jobscraper.web.app.serve",
        lambda paths, config, **kwargs: served.append((paths, config, kwargs)),
    )

    code = main(["ui"])

    assert code == 0
    assert served


def test_fetch_skips_incomplete_filter_with_reason(app_paths, config, monkeypatch, capsys):
    config.classify_when = "on_fetch"
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.fetch.run_fetch",
        lambda paths, cfg, db: FetchResult(
            channels_total=1,
            channels_ok=1,
            new_posts=1,
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Classification: keywords skipped" in out
    assert "Keyword mode needs at least one keyword" in out
    assert "New Posts stay Pending." in out


def test_fetch_manual_with_incomplete_filter_reports_manual(
    app_paths, config, monkeypatch, capsys
):
    config.classify_when = "manual"
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.fetch.run_fetch",
        lambda paths, cfg, db: FetchResult(
            channels_total=1,
            channels_ok=1,
            new_posts=1,
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Classification: keywords, manual." in out
    assert "Warning: Keyword mode needs at least one keyword" in out
    assert "New Posts stay Pending." in out
    assert "skipped" not in out


def test_fetch_reports_manual_classification(app_paths, config, monkeypatch, capsys):
    from jobscraper.config import set_filter_keywords

    config.classify_when = "manual"
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.fetch.run_fetch",
        lambda paths, cfg, db: FetchResult(
            channels_total=1,
            channels_ok=1,
            new_posts=1,
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Classification: keywords, manual." in out
    assert "js classify" in out


def test_fetch_reports_incomplete_ai_filter(app_paths, config, monkeypatch, capsys):
    config.filter_mode = "ai"
    config.filter_ai_prompt = ""
    config.ai_model = "local"
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.fetch.run_fetch",
        lambda paths, cfg, db: FetchResult(
            channels_total=1,
            channels_ok=1,
            new_posts=1,
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Classification: ai skipped" in out
    assert "AI mode needs a prompt" in out


def test_fetch_reports_keywords_on_fetch(app_paths, config, monkeypatch, capsys):
    from jobscraper.config import set_filter_keywords
    from jobscraper.models import ClassifyResult

    config.classify_when = "on_fetch"
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.fetch.run_fetch",
        lambda paths, cfg, db: FetchResult(
            channels_total=1,
            channels_ok=1,
            new_posts=1,
        ),
    )
    monkeypatch.setattr(
        "jobscraper.classify.run_classify",
        lambda paths, cfg, db, progress=None: ClassifyResult(
            total=1, matched=1, message="Classified 1: 1 matched."
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Classification: keywords, on_fetch." in out
    assert "Classified 1" in out


class _FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def test_config_set_api_key_uses_environment(app_paths, config, monkeypatch, capsys):
    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.setenv("JOBSCRAPER_AI_API_KEY", "env-key")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    code = main(
        ["--data-dir", str(app_paths.root), "config", "set", "ai.api_key", "-"]
    )
    out = capsys.readouterr().out

    assert code == 0
    assert "env-key" not in out
    assert not app_paths.secrets.exists()
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    assert get_api_key(app_paths, backend=fake) == "env-key"


def test_config_set_api_key_from_stdin_saves_to_keyring_without_echo(
    app_paths, config, monkeypatch, capsys
):
    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("stdin-secret\n"))

    code = main(
        ["--data-dir", str(app_paths.root), "config", "set", "ai.api_key", "-"]
    )
    out = capsys.readouterr().out

    assert code == 0
    assert "stdin-secret" not in out
    assert "OS keyring" in out
    assert not app_paths.secrets.exists()
    assert get_api_key(app_paths, backend=fake) == "stdin-secret"


def test_config_set_api_key_tty_uses_getpass(app_paths, config, monkeypatch, capsys):
    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)

    class Tty(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr("sys.stdin", Tty())
    monkeypatch.setattr("jobscraper.cli.getpass.getpass", lambda _prompt: "tty-secret")

    code = main(
        ["--data-dir", str(app_paths.root), "config", "set", "ai.api_key", "-"]
    )
    out = capsys.readouterr().out

    assert code == 0
    assert "tty-secret" not in out
    assert get_api_key(app_paths, backend=fake) == "tty-secret"


def test_config_set_api_key_fails_closed_when_keyring_unavailable(
    app_paths, config, monkeypatch, capsys
):
    from jobscraper.config import ConfigError

    def boom():
        raise ConfigError("OS keyring backend is unavailable. Set JOBSCRAPER_AI_API_KEY.")

    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", boom)
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("secret\n"))

    code = main(
        ["--data-dir", str(app_paths.root), "config", "set", "ai.api_key", "-"]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert "JOBSCRAPER_AI_API_KEY" in captured.err
    assert not app_paths.secrets.exists()


def test_channels_text_fallback_lists_before_prompt(
    app_paths, monkeypatch, capsys
):
    from jobscraper.models import ChannelInfo

    class FakeSession:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            return self

        def stop(self):
            pass

        def list_channels(self):
            return [ChannelInfo("a@newsletter", "A")]

    monkeypatch.setattr("jobscraper.whatsapp.WhatsAppSession", FakeSession)
    monkeypatch.setattr("sys.stdin", io.StringIO("1\n"))

    code = main(["--data-dir", str(app_paths.root), "channels"])
    out = capsys.readouterr().out

    assert code == 0
    assert out.index("1. A (") < out.index("Channels to toggle")


def test_channel_checkbox_marks_enabled_channels(monkeypatch):
    import questionary

    import jobscraper.cli as cli

    captured = {}

    class FakePrompt:
        def ask(self):
            return []

    def fake_checkbox(message, choices, **kwargs):
        captured["message"] = message
        captured["choices"] = choices
        captured["kwargs"] = kwargs
        return FakePrompt()

    monkeypatch.setattr(questionary, "checkbox", fake_checkbox)
    monkeypatch.setattr(cli, "_picker_output", lambda: "sentinel")

    channels = [
        {"jid": "a@newsletter", "name": "A", "enabled": 1},
        {"jid": "b@newsletter", "name": "B", "enabled": 0},
    ]

    assert cli._ask_channel_checkbox(channels) == []
    assert captured["kwargs"]["output"] == "sentinel"
    assert captured["choices"][0].checked is True
    assert captured["choices"][1].checked is False
    assert captured["choices"][0].value == "a@newsletter"


def test_channel_picker_applies_selection(monkeypatch):
    import jobscraper.cli as cli

    channels = [
        {"jid": "a@newsletter", "name": "A", "enabled": 0},
        {"jid": "b@newsletter", "name": "B", "enabled": 1},
    ]
    monkeypatch.setattr(cli, "_ask_channel_checkbox", lambda _channels: ["b@newsletter"])

    picked = cli._channel_picker(channels)

    assert picked is not None
    assert [channel["enabled"] for channel in picked] == [0, 1]


def test_channel_picker_can_disable_everything(monkeypatch):
    import jobscraper.cli as cli

    channels = [{"jid": "a@newsletter", "name": "A", "enabled": 1}]
    monkeypatch.setattr(cli, "_ask_channel_checkbox", lambda _channels: [])

    picked = cli._channel_picker(channels)

    assert picked is not None
    assert picked[0]["enabled"] == 0


def test_channel_picker_cancel(monkeypatch):
    import jobscraper.cli as cli

    channels = [{"jid": "a@newsletter", "name": "A", "enabled": 0}]
    monkeypatch.setattr(cli, "_ask_channel_checkbox", lambda _channels: None)

    assert cli._channel_picker(channels) is None


def test_classify_progress_non_tty_prints_key_lines():
    from jobscraper.cli import _ClassifyProgress
    from jobscraper.models import ClassifyResult

    stream = io.StringIO()
    progress = _ClassifyProgress(stream)
    result = ClassifyResult(total=12)

    progress(0, 12, "", result)
    progress(3, 12, "", result)
    progress(10, 12, "", result)
    progress(12, 12, "", result)

    lines = stream.getvalue().splitlines()
    assert len(lines) == 3
    assert "0/12" in lines[0]
    assert "10/12" in lines[1]
    assert "12/12" in lines[2]


def test_classify_progress_tty_overwrites_line():
    from jobscraper.cli import _ClassifyProgress
    from jobscraper.models import ClassifyResult

    class Tty(io.StringIO):
        def isatty(self):
            return True

    stream = Tty()
    progress = _ClassifyProgress(stream)
    result = ClassifyResult(total=2)

    progress(0, 2, "", result)
    progress(1, 2, "AI request 1/2", result)
    progress(2, 2, "", result)
    progress.finish()

    value = stream.getvalue()
    assert value.count("\r") == 3
    assert value.endswith("\n")


def test_config_without_subcommand_explains_settings(app_paths, capsys):
    code = main(["--data-dir", str(app_paths.root), "config"])
    out = capsys.readouterr().out

    assert code == 0
    assert "How to edit" in out
    assert "fetch.interval_minutes = 15" in out
    assert "classify.when = on_fetch" in out
    assert "filter.mode = keywords" in out
    assert "ai.api_key" in out
    assert "js config set fetch.interval_minutes 30" in out
    assert "default on_fetch" in out
    assert "default keywords" in out
    assert "default http://127.0.0.1:11434/v1" in out
    assert "default 127.0.0.1" in out
    assert "ai.timeout_seconds = 180" in out
    assert "Range 5-600" in out


def test_config_help_subcommand_explains_settings(app_paths, capsys):
    code = main(["--data-dir", str(app_paths.root), "config", "help"])
    out = capsys.readouterr().out

    assert code == 0
    assert "web.port = 8765" in out
    assert "Range 1-65535" in out


def test_config_show_prints_effective_json(app_paths, capsys):
    code = main(["--data-dir", str(app_paths.root), "config", "show"])
    out = capsys.readouterr().out

    assert code == 0
    assert '"interval_minutes": 15' in out
    assert '"classify"' in out
    assert '"backend": "api"' in out
    assert '"binary_path": ""' in out
    assert '"batch_size": 10' in out


def test_config_show_never_leaks_secrets(app_paths, monkeypatch, capsys):
    from jobscraper.config import save_api_key

    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.setenv("JOBSCRAPER_AI_API_KEY", "env-super-secret")
    save_api_key(app_paths, "disk-super-secret")

    code = main(["--data-dir", str(app_paths.root), "config", "show"])
    out = capsys.readouterr().out

    assert code == 0
    assert "env-super-secret" not in out
    assert "disk-super-secret" not in out


def test_config_set_cli_backend_switches_classify_when_and_warns(
    app_paths, config, capsys
):
    from jobscraper.config import load_config

    assert config.classify_when == "on_fetch"

    code = main(
        ["--data-dir", str(app_paths.root), "config", "set", "ai.backend", "opencode"]
    )
    out = capsys.readouterr().out

    assert code == 0
    assert "manual" in out
    assert "js config set classify.when on_fetch" in out
    loaded = load_config(app_paths)
    assert loaded.ai_backend == "opencode"
    assert loaded.classify_when == "manual"


def test_filter_show_ai_api_includes_endpoint_and_isolation(
    app_paths, config, capsys
):
    from jobscraper.config import set_filter_mode, set_filter_prompt

    config.ai_backend = "api"
    config.ai_base_url = "http://127.0.0.1:11434/v1"
    config.ai_model = "qwen2.5:7b"
    set_filter_prompt(config, "Backend jobs")
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    code = main(["--data-dir", str(app_paths.root), "filter", "show"])
    out = capsys.readouterr().out

    assert code == 0
    assert "AI backend: api (zero-tool)" in out
    assert "AI endpoint: http://127.0.0.1:11434/v1" in out
    assert "AI model: qwen2.5:7b" in out


def test_filter_show_ai_cli_omits_endpoint_and_defaults_model(
    app_paths, config, capsys
):
    from jobscraper.config import set_filter_mode, set_filter_prompt

    config.ai_backend = "opencode"
    config.ai_base_url = "http://ignored.invalid/v1"
    config.ai_model = ""
    set_filter_prompt(config, "Backend jobs")
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    code = main(["--data-dir", str(app_paths.root), "filter", "show"])
    out = capsys.readouterr().out

    assert code == 0
    assert "AI backend: opencode (best-effort, no Windows OS sandbox)" in out
    assert "AI endpoint:" not in out
    assert "ignored.invalid" not in out
    assert "AI model: (default)" in out


def test_status_shows_ai_backend_and_isolation_without_secrets(
    app_paths, config, monkeypatch, capsys
):
    from jobscraper.config import save_api_key

    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.setenv("JOBSCRAPER_AI_API_KEY", "env-super-secret")
    save_api_key(app_paths, "disk-super-secret")
    config.ai_backend = "opencode"
    config.ai_model = ""
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, config: "Schedule: not installed",
    )

    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out

    assert code == 0
    assert "AI backend: opencode (best-effort, no Windows OS sandbox)" in out
    assert "AI model: (default)" in out
    assert "env-super-secret" not in out
    assert "disk-super-secret" not in out


def test_config_help_lists_new_ai_fields(app_paths, capsys):
    code = main(["--data-dir", str(app_paths.root), "config"])
    out = capsys.readouterr().out

    assert code == 0
    assert "ai.backend = api" in out
    assert "ai.binary_path" in out
    assert "ai.batch_size = 10" in out
    assert "Range 1-50" in out


def test_config_reference_does_not_print_secret(app_paths, monkeypatch, capsys):
    from jobscraper.config import save_api_key

    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    save_api_key(app_paths, "super-secret", backend=fake)

    code = main(["--data-dir", str(app_paths.root), "config"])
    out = capsys.readouterr().out

    assert code == 0
    assert "super-secret" not in out
    assert "(set in OS keyring)" in out


def test_config_help_and_show_and_status_warn_on_legacy_secrets(
    app_paths, config, monkeypatch, capsys
):
    import json

    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, config: "Schedule: not installed",
    )
    app_paths.secrets.write_text(
        json.dumps({"ai_api_key": "legacy-secret"}), encoding="utf-8"
    )

    assert main(["--data-dir", str(app_paths.root), "config", "help"]) == 0
    help_out = capsys.readouterr().out
    assert "legacy-secret" not in help_out
    assert "js config set ai.api_key -" in help_out

    assert main(["--data-dir", str(app_paths.root), "config", "show"]) == 0
    show_cap = capsys.readouterr()
    assert json.loads(show_cap.out)["schema_version"] == 1
    assert "legacy-secret" not in show_cap.out + show_cap.err
    assert "js config set ai.api_key -" in show_cap.err

    assert main(["--data-dir", str(app_paths.root), "status"]) == 0
    status_out = capsys.readouterr().out
    assert "legacy-secret" not in status_out
    assert "js config set ai.api_key -" in status_out
    assert app_paths.secrets.exists()


def test_filter_without_subcommand_shows_filter(app_paths, config, capsys):
    code = main(["--data-dir", str(app_paths.root), "filter"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Mode: keywords" in out


def test_status_shows_scheduler_state(app_paths, config, monkeypatch, capsys):
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, config: "Schedule: installed\ninterval_minutes=60",
    )

    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Schedule: installed" in out
    assert "interval_minutes=60" in out


def test_status_survives_scheduler_error(app_paths, config, monkeypatch, capsys):
    from jobscraper.scheduler import SchedulerError

    def fail(paths, config):
        raise SchedulerError("PowerShell was not found")

    monkeypatch.setattr("jobscraper.cli.schedule_status", fail)

    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Schedule: unavailable" in out
    assert "PowerShell was not found" in out
    assert "Pending:" in out


def test_status_shows_ai_endpoint_in_keyword_mode(
    app_paths, config, monkeypatch, capsys
):
    config.ai_base_url = "http://127.0.0.1:9999/v1"
    config.ai_model = "test-model"
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, config: "Schedule: not installed",
    )

    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out

    assert code == 0
    assert "AI: http://127.0.0.1:9999/v1 / test-model" in out


def test_schedule_without_subcommand_shows_status(app_paths, config, monkeypatch, capsys):
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, config: f"Schedule: not installed. Config interval: {config.fetch_interval_minutes} minutes.",
    )

    code = main(["--data-dir", str(app_paths.root), "schedule"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Config interval: 15 minutes" in out


def test_schedule_install_uses_config_interval(app_paths, config, monkeypatch, capsys):
    config.fetch_interval_minutes = 30
    save_config(app_paths, config)
    captured: dict[str, int] = {}

    def fake_install(paths, cfg):
        captured["interval"] = cfg.fetch_interval_minutes
        return f"Installed every {cfg.fetch_interval_minutes} minutes."

    monkeypatch.setattr("jobscraper.cli.install", fake_install)

    code = main(["--data-dir", str(app_paths.root), "schedule", "install"])
    out = capsys.readouterr().out

    assert code == 0
    assert captured["interval"] == 30
    assert "Installed every 30 minutes." in out


def test_fetch_source_wuzzuf_forwards_source_and_prints_summary(
    app_paths, config, monkeypatch, capsys
):
    from jobscraper.config import set_filter_keywords
    from jobscraper.models import ClassifyResult

    config.classify_when = "on_fetch"
    set_filter_keywords(config, ["python"])
    save_config(app_paths, config)
    captured = {}

    def fake_run_fetch(paths, cfg, db, *, source=None):
        captured["source"] = source
        return FetchResult(
            new_posts=4,
            sources_total=1,
            sources_ok=1,
            sources={
                "wuzzuf": {"new": 4, "skipped_seen": 6, "fetched": 10}
            },
        )

    monkeypatch.setattr("jobscraper.fetch.run_fetch", fake_run_fetch)
    monkeypatch.setattr(
        "jobscraper.classify.run_classify",
        lambda paths, cfg, db, progress=None: ClassifyResult(
            total=4, matched=2, message="Classified 4: 2 matched."
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch", "--source", "wuzzuf"])
    out = capsys.readouterr().out

    assert code == 0
    assert captured["source"] == "wuzzuf"
    assert "[wuzzuf] 4 new, 6 skipped (seen), 10 fetched" in out
    assert "Classified 4" in out


def test_fetch_source_invalid_exits_nonzero(app_paths, capsys):
    import pytest

    with pytest.raises(SystemExit) as exc_info:
        main(["--data-dir", str(app_paths.root), "fetch", "--source", "invalid"])
    assert exc_info.value.code != 0
    assert "invalid" in capsys.readouterr().err


def test_fetch_prints_filtered_out_and_whatsapp_source_error(
    app_paths, config, monkeypatch, capsys
):
    config.classify_when = "manual"
    save_config(app_paths, config)

    def fake_run_fetch(paths, cfg, db):
        return FetchResult(
            channels_total=1,
            channels_ok=0,
            channels_failed=0,
            new_posts=2,
            sources_total=2,
            sources_ok=1,
            sources_failed=1,
            errors=["whatsapp: WhatsApp disconnected"],
            sources={
                "whatsapp": {
                    "new": 0,
                    "error": "WhatsApp disconnected",
                    "ok": False,
                },
                "wuzzuf": {
                    "new": 2,
                    "skipped_seen": 3,
                    "filtered_out": 5,
                    "fetched": 10,
                    "ok": True,
                },
            },
        )

    monkeypatch.setattr("jobscraper.fetch.run_fetch", fake_run_fetch)

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "[whatsapp] error: WhatsApp disconnected" in out
    assert "[wuzzuf] 2 new, 3 skipped (seen), 5 filtered out, 10 fetched" in out


def test_sources_list_shows_wuzzuf_state_and_observed_facets(
    app_paths, config, db, capsys
):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=False)
    db.update_source_state("wuzzuf", last_fetched_at=1_700_000_000, last_error="HTTP 403")
    db.save_external_post(
        "wuzzuf",
        "job-1",
        "Backend Engineer",
        categories="IT/Software Development, Engineering - Telecom",
        career_level="Experienced",
    )

    code = main(["--data-dir", str(app_paths.root), "sources"])
    out = capsys.readouterr().out

    assert code == 0
    assert "Wuzzuf" in out
    assert "wuzzuf" in out
    assert "disabled" in out
    assert "HTTP 403" in out
    assert "IT/Software Development" in out
    assert "Engineering - Telecom" in out
    assert "Experienced" in out


def test_sources_enable_and_disable_preserve_other_config_keys(
    app_paths, config, db, capsys
):
    import json

    raw = config.to_dict()
    raw["sources"]["wuzzuf"]["enabled"] = False
    raw["sources"]["wuzzuf"]["page_size"] = 40
    raw["sources"]["wuzzuf"]["countries"] = ["EG"]
    raw["fetch"]["interval_minutes"] = 30
    app_paths.config.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    code = main(["--data-dir", str(app_paths.root), "sources", "enable", "wuzzuf"])
    out = capsys.readouterr().out
    assert code == 0
    assert "enabled" in out.lower()

    after_enable = json.loads(app_paths.config.read_text(encoding="utf-8"))
    assert after_enable["sources"]["wuzzuf"]["enabled"] is True
    assert after_enable["sources"]["wuzzuf"]["page_size"] == 40
    assert after_enable["sources"]["wuzzuf"]["countries"] == ["EG"]
    assert after_enable["fetch"]["interval_minutes"] == 30
    assert db.get_source("wuzzuf")["enabled"] == 1

    code = main(["--data-dir", str(app_paths.root), "sources", "disable", "wuzzuf"])
    out = capsys.readouterr().out
    assert code == 0
    assert "disabled" in out.lower()

    after_disable = json.loads(app_paths.config.read_text(encoding="utf-8"))
    assert after_disable["sources"]["wuzzuf"]["enabled"] is False
    assert after_disable["sources"]["wuzzuf"]["page_size"] == 40
    assert after_disable["sources"]["wuzzuf"]["countries"] == ["EG"]
    assert after_disable["fetch"]["interval_minutes"] == 30
    assert db.get_source("wuzzuf")["enabled"] == 0


def test_sources_rejects_unknown_source_name(app_paths, capsys):
    import pytest

    with pytest.raises(SystemExit) as exc_info:
        main(["--data-dir", str(app_paths.root), "sources", "enable", "linkedin"])
    assert exc_info.value.code != 0
    assert "linkedin" in capsys.readouterr().err


def test_sources_enable_preserves_invalid_config_file(app_paths, capsys):
    broken = '{"schema_version": 1, "sources": {"wuzzuf": {"max_new_per_run": "bad"}}}\n'
    app_paths.config.write_text(broken, encoding="utf-8")

    code = main(["--data-dir", str(app_paths.root), "sources", "enable", "wuzzuf"])
    err = capsys.readouterr().err

    assert code == 1
    assert "max_new_per_run" in err
    assert app_paths.config.read_text(encoding="utf-8") == broken


def test_status_shows_external_sources_alongside_channels(
    app_paths, config, db, monkeypatch, capsys
):
    import json

    from jobscraper.models import ChannelInfo, FetchedItem

    config.wuzzuf.enabled = True
    save_config(app_paths, config)
    db.sync_channels([ChannelInfo("a@newsletter", "Egypt Jobs")])
    db.set_channel_enabled("a@newsletter", True)
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", 1, "WA job 1", True),
            FetchedItem("a@newsletter", 2, "WA job 2", True),
        ],
    )
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=False)
    db.save_external_post("wuzzuf", "wz-1", "Wuzzuf job 1")
    db.update_source_state("wuzzuf", last_fetched_at=1_700_000_000, last_error="HTTP 429")
    run_id = db.start_fetch_run()
    db.finish_fetch_run(
        run_id,
        status="ok",
        channels_total=1,
        channels_ok=1,
        channels_failed=0,
        new_posts=2,
        error="wuzzuf: HTTP 429",
        sources_total=2,
        sources_ok=1,
        sources_failed=1,
        sources_json=json.dumps(
            {
                "whatsapp": {"new": 2, "ok": True},
                "wuzzuf": {"new": 0, "error": "HTTP 429", "ok": False},
            }
        ),
    )
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, cfg: "Schedule: not installed",
    )

    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out

    assert code == 0
    assert "  Fetch sources: 1 ok, 1 failed" in out
    assert "wuzzuf: HTTP 429" in out
    assert "Channels:" in out
    assert "Egypt Jobs" in out
    assert "; 2 posts" in out
    assert "\nExternal Sources:\n" in out
    assert "\nSources:\n" not in out
    assert "Wuzzuf (wuzzuf) enabled" in out
    assert "; 1 post" in out
    assert "error: HTTP 429" in out


def test_config_show_includes_sources_settings_without_secrets(
    app_paths, config, monkeypatch, capsys
):
    import json

    from jobscraper.config import save_api_key

    fake = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake)
    save_api_key(app_paths, "super-secret-value")
    config.wuzzuf.enabled = True
    config.wuzzuf.page_size = 30
    save_config(app_paths, config)

    code = main(["--data-dir", str(app_paths.root), "config", "show"])
    out = capsys.readouterr().out

    assert code == 0
    data = json.loads(out)
    assert data["sources"]["wuzzuf"]["enabled"] is True
    assert data["sources"]["wuzzuf"]["page_size"] == 30
    assert data["sources"]["wuzzuf"]["max_new_per_run"] == 200
    assert "super-secret-value" not in out


def test_channels_remains_whatsapp_only():
    subparsers = _subcommands(build_parser())
    desc = subparsers["channels"].description or ""
    assert "WhatsApp" in desc
    assert "wuzzuf" not in desc.lower()


def test_schedule_print_targets_single_fetch_command(app_paths, config, capsys):
    code = main(["--data-dir", str(app_paths.root), "schedule", "print"])
    out = capsys.readouterr().out

    assert code == 0
    assert "fetch" in out
    assert "--source" not in out
