from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from jobscraper.models import ChannelInfo, FetchedItem
from jobscraper.web.app import _Handler


def test_api_counts_and_review(app_paths, config, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 1, "Java role", True)])
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: java",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    def factory(*args, **kwargs):
        return _Handler(*args, db=db, config=config, **kwargs)

    server = ThreadingHTTPServer(("127.0.0.1", 0), factory)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(base + "/api/counts") as response:
            counts = json.loads(response.read())
        assert counts["unreviewed"] == 1

        request = urllib.request.Request(
            base + "/api/review",
            data=json.dumps({"hash": digest, "reviewed": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            assert json.loads(response.read())["ok"] is True
        with urllib.request.urlopen(base + "/api/counts") as response:
            counts = json.loads(response.read())
        assert counts["reviewed"] == 1
    finally:
        server.shutdown()
        server.server_close()
