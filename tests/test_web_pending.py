from __future__ import annotations

import threading
import urllib.request
from http.server import ThreadingHTTPServer

from jobscraper.web.app import _Handler


def test_home_always_shows_pending_count(db, config):
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        lambda *args, **kwargs: _Handler(
            *args, db=db, config=config, **kwargs
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{server.server_port}/"
        ) as response:
            html = response.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert "Pending: 0" in html
    assert "Run js classify in a terminal." in html
    assert "Run `js classify`" not in html
