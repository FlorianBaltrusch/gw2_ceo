"""Keeps the Changes page's version histories up to date on the server.

    .venv/bin/python history_worker.py

Sweeps the Guild Wars 2 Wiki at the start and every 6 hours (only the pages
that changed) and writes the documents into assets/cache/history/; the app
serves the newer of these and the committed assets/history/. On the server it
runs as deploy/gw2ceo-history.service. fetch_history.py still renews the
committed copy.
"""
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gw2ceo import history, updater  # noqa: E402


def main() -> int:
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    updater.start()
    print(f"history worker running; documents in {history.LIVE}", flush=True)
    stop.wait()
    updater.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
