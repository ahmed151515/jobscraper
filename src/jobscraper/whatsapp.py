"""Thin adapter around neonize. Only Auth, Channels, and Fetch use this module."""

from __future__ import annotations

import contextlib
import io
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, TextIO

from neonize import NewClient, extract_text
from neonize.events import (
    ClientOutdatedEv,
    ConnectedEv,
    DisconnectedEv,
    LoggedOutEv,
)
from neonize.types import MessageServerID
from neonize.utils import build_jid

from .errors import WhatsAppError
from .models import ChannelInfo, FetchedItem

log = logging.getLogger(__name__)


def jid_text(jid: object) -> str:
    user = getattr(jid, "User", "")
    server = getattr(jid, "Server", "")
    if user and server:
        return f"{user}@{server}"
    return str(jid)


def jid_from_text(value: str):
    user, separator, server = value.partition("@")
    if not separator or not user or not server:
        raise WhatsAppError(f"invalid Channel JID: {value!r}")
    return build_jid(user, server)


def _terminal_qr(data: bytes, stream: TextIO | None = None) -> None:
    try:
        import segno

        stream = stream or sys.stdout
        segno.make_qr(data).terminal(compact=True, out=stream)
        stream.flush()
    except Exception as exc:  # QR display must not break the login callback
        log.warning("cannot render terminal QR: %s", exc)


@contextmanager
def _silenced_fd_output() -> Iterator[None]:
    """Mute C/Go writes to stdout and stderr for the handshake, then restore."""
    try:
        if sys.stdout is not None:
            sys.stdout.flush()
        if sys.stderr is not None:
            sys.stderr.flush()
        saved_out = os.dup(1)
        saved_err = os.dup(2)
    except (OSError, ValueError):
        yield
        return
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        yield
    finally:
        os.dup2(saved_out, 1)
        os.dup2(saved_err, 2)
        os.close(devnull)
        os.close(saved_out)
        os.close(saved_err)


class WhatsAppSession:
    """Own one neonize client and serialize all calls on this object.

    neonize runs the blocking Go connect loop on its own worker thread.
    This class adds a second, explicit thread so the command can wait for
    ConnectedEv and then call client methods from the main thread.
    """

    def __init__(
        self,
        session_db: Path,
        *,
        allow_qr: bool = False,
        timeout: float | None = 30.0,
        qr_path: Path | None = None,
        qr_callback: Callable[[bytes], None] | None = None,
    ):
        self.session_db = Path(session_db)
        self.allow_qr = allow_qr
        self.timeout = timeout
        self.qr_path = Path(qr_path) if qr_path else None
        self.qr_callback = qr_callback
        self.client: NewClient | None = None
        self.me = None
        self.connected = threading.Event()
        self.logged_out = threading.Event()
        self.fatal = threading.Event()
        self.connect_done = threading.Event()
        self.error: BaseException | None = None
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._qr_seen = False
        self._stdout: TextIO = sys.stdout

    @property
    def is_connected(self) -> bool:
        return self.connected.is_set() and not self.fatal.is_set()

    def _on_qr(self, client: NewClient, data: bytes) -> None:
        if not self.allow_qr:
            return
        self._qr_seen = True
        if self.qr_path is not None:
            try:
                import segno

                self.qr_path.parent.mkdir(parents=True, exist_ok=True)
                segno.make_qr(data).save(str(self.qr_path))
            except Exception as exc:
                log.warning("cannot save QR image: %s", exc)
        if self.qr_callback is not None:
            self.qr_callback(data)
        else:
            _terminal_qr(data, self._stdout)

    def _on_connected(self, client: NewClient, event: object) -> None:
        self.connected.set()

    def _on_logged_out(self, client: NewClient, event: object) -> None:
        if not self._stopping:
            self.fatal.set()
            self.logged_out.set()
            self.error = WhatsAppError("WhatsApp session logged out")

    def _on_client_outdated(self, client: NewClient, event: object) -> None:
        if not self._stopping or not self.connected.is_set():
            self.fatal.set()
            self.error = WhatsAppError(
                "WhatsApp rejected this client version (405 Client outdated). "
                "Upgrade neonize / update Job Scraper to a newer build."
            )

    def _on_disconnected(self, client: NewClient, event: object) -> None:
        if not self._stopping and not self.connected.is_set():
            self.fatal.set()
            if self.error is None:
                self.error = WhatsAppError("WhatsApp disconnected before login")

    def _run_connect(self) -> None:
        assert self.client is not None
        try:
            self.client.connect()
        except BaseException as exc:  # surface on the command thread
            self.error = exc
            self.fatal.set()
            log.exception("WhatsApp connect failed")
        finally:
            self.connect_done.set()

    def start(self) -> "WhatsAppSession":
        if not self.allow_qr:
            if not self.session_db.exists() or self.session_db.stat().st_size == 0:
                raise WhatsAppError("No saved WhatsApp session. Run `js auth` first.")

        self.session_db.parent.mkdir(parents=True, exist_ok=True)
        self.client = NewClient(str(self.session_db), uuid="jobscraper")
        if self.allow_qr:
            self.client.event.qr(self._on_qr)
        else:
            self.client.event.qr(lambda *_: None)

        self.client.event(ConnectedEv)(self._on_connected)
        self.client.event(ClientOutdatedEv)(self._on_client_outdated)
        self.client.event(LoggedOutEv)(self._on_logged_out)
        self.client.event(DisconnectedEv)(self._on_disconnected)

        self._thread = threading.Thread(
            target=self._run_connect, name="jobscraper-whatsapp", daemon=False
        )
        self._stdout = sys.stdout
        if self.allow_qr:
            try:
                self._stdout = os.fdopen(
                    os.dup(1), "w", encoding="utf-8", errors="replace"
                )
            except OSError:
                self._stdout = sys.stdout

        deadline = None if self.timeout is None else time.monotonic() + self.timeout
        try:
            with contextlib.redirect_stdout(io.StringIO()), _silenced_fd_output():
                self._thread.start()
                while True:
                    if self.connected.is_set():
                        break
                    if self.fatal.is_set() or self.connect_done.is_set():
                        break
                    if deadline is not None and time.monotonic() >= deadline:
                        break
                    time.sleep(0.1)
        except KeyboardInterrupt:
            self.stop()
            raise

        if not self.connected.is_set():
            self.stop()
            message = "WhatsApp connection timed out"
            if isinstance(self.error, BaseException):
                message = str(self.error)
            elif not self.allow_qr:
                message = "WhatsApp session did not connect. Run `js auth`."
            elif not self._qr_seen:
                message = "No QR was received from WhatsApp"
            raise WhatsAppError(message)

        try:
            self.me = self.client.get_me()
        except Exception as exc:
            self.stop()
            raise WhatsAppError(f"connected but get_me() failed: {exc}") from exc
        return self

    def stop(self) -> None:
        self._stopping = True
        client = self.client
        if client is not None:
            try:
                client.stop()
            except Exception:
                log.debug("client.stop() failed", exc_info=True)
        thread = self._thread
        if thread is not None:
            thread.join(timeout=30.0)
            if thread.is_alive():
                log.warning("WhatsApp connect thread did not exit within 30 seconds")
        if self._stdout is not sys.stdout:
            try:
                self._stdout.close()
            except Exception:
                pass
        self.client = None

    def __enter__(self) -> "WhatsAppSession":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # Queries -----------------------------------------------------------

    def list_channels(self) -> list[ChannelInfo]:
        if self.client is None:
            raise WhatsAppError("WhatsApp session is not started")
        result: list[ChannelInfo] = []
        for meta in self.client.get_subscribed_newletters():
            try:
                name = meta.ThreadMeta.Name.Text
            except Exception:
                name = ""
            result.append(
                ChannelInfo(
                    jid=jid_text(meta.ID),
                    name=name or jid_text(meta.ID),
                    subscribers=int(getattr(meta.ThreadMeta, "SubscriberCount", 0)),
                )
            )
        return result

    def fetch_page(
        self, channel_jid: str, count: int = 50, before: int = 0
    ) -> list[FetchedItem]:
        if self.client is None:
            raise WhatsAppError("WhatsApp session is not started")
        jid = jid_from_text(channel_jid)
        messages = self.client.get_newsletter_messages(
            jid,
            int(count),
            MessageServerID(int(before)),
        )
        items: list[FetchedItem] = []
        for message in messages:
            has_message = False
            try:
                has_message = bool(message.HasField("Message"))
            except ValueError:
                has_message = False
            text = ""
            if has_message:
                try:
                    text = (extract_text(message.Message) or "").strip()
                except Exception:
                    text = ""
            items.append(
                FetchedItem(
                    channel_jid=channel_jid,
                    server_id=int(message.MessageServerID),
                    text=text,
                    has_message=has_message,
                )
            )
        return items

    def my_jid(self) -> str:
        if self.me is None:
            return ""
        return jid_text(getattr(self.me, "JID", ""))

    def push_name(self) -> str:
        if self.me is None:
            return ""
        return str(getattr(self.me, "PushName", "") or "")
