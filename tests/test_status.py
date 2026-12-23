from __future__ import annotations

from pathlib import Path

from filelock import FileLock

from jobscraper.status import active_locks, is_lock_held, read_log_tail


def test_is_lock_held_missing_file_returns_false_without_creating(tmp_path: Path):
    lock_path = tmp_path / "fetch.lock"

    assert is_lock_held(lock_path) is False
    assert not lock_path.exists()


def test_is_lock_held_unlocked_existing_file_returns_false(tmp_path: Path):
    lock_path = tmp_path / "fetch.lock"
    lock_path.write_text("", encoding="utf-8")

    assert is_lock_held(lock_path) is False


def test_is_lock_held_reports_held_lock_without_blocking(tmp_path: Path):
    lock_path = tmp_path / "fetch.lock"
    with FileLock(str(lock_path)):
        assert is_lock_held(lock_path) is True

    assert is_lock_held(lock_path) is False


def test_active_locks_checks_fetch_classify_and_whatsapp(app_paths):
    assert active_locks(app_paths) == {
        "fetch.lock": False,
        "classify.lock": False,
        "whatsapp.lock": False,
    }
    assert not app_paths.lock("fetch.lock").exists()
    assert not app_paths.lock("classify.lock").exists()
    assert not app_paths.lock("whatsapp.lock").exists()

    with FileLock(str(app_paths.lock("classify.lock"))):
        assert active_locks(app_paths) == {
            "fetch.lock": False,
            "classify.lock": True,
            "whatsapp.lock": False,
        }


def test_read_log_tail_missing_file_returns_empty_string(tmp_path: Path):
    assert read_log_tail(tmp_path / "missing.log") == ""


def test_read_log_tail_returns_last_n_lines(tmp_path: Path):
    log_file = tmp_path / "jobscraper.log"
    content = "\n".join(f"line {i}" for i in range(1, 11)) + "\n"
    log_file.write_text(content, encoding="utf-8")

    assert read_log_tail(log_file, lines=3) == "line 8\nline 9\nline 10"
    assert read_log_tail(log_file, lines=50) == "\n".join(f"line {i}" for i in range(1, 11))
    assert read_log_tail(log_file, lines=0) == ""


def test_read_log_tail_respects_max_bytes_without_partial_first_line(tmp_path: Path):
    log_file = tmp_path / "console-output.log"
    lines = [f"2026-12-23 [INFO] entry-{i:04d} payload-padding-xxxx" for i in range(200)]
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    tail = read_log_tail(log_file, lines=50, max_bytes=400)
    tail_lines = tail.splitlines()

    assert tail_lines[-1] == lines[-1]
    assert len(tail_lines) > 0
    assert len(tail_lines) < 50
    for line in tail_lines:
        assert line.startswith("2026-12-23 [INFO] entry-")


def test_read_log_tail_handles_utf8_and_single_long_line(tmp_path: Path):
    log_file = tmp_path / "arabic.log"
    log_file.write_text("وظيفة مطور بايثون " * 20, encoding="utf-8")

    tail = read_log_tail(log_file, lines=5, max_bytes=64)
    assert len(tail) > 0
    assert len(tail.encode("utf-8")) <= 128
