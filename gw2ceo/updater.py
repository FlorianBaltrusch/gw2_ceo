"""Keeps the version histories (the Changes page, the arrows on the builds)
up to date: history_worker.py, its own process on the server
(deploy/gw2ceo-history.service; gunicorn runs several workers, so not a
thread in the app).

    at the start and every 6 hours: ask the wiki which pages changed, download
    those, write the documents into history.LIVE (the app serves the newer of
    these and the committed assets/history) and download the icons they name

The first run on a fresh checkout downloads every page (~2,500, a few
minutes); later runs ask only for the revision ids. Errors (network down ...)
are retried after 10 minutes.
"""
from __future__ import annotations

import threading
import time
import traceback

from gw2ceo import history

HISTORY_EVERY = 6 * 3600
RETRY = 600

_stop = threading.Event()
_thread: threading.Thread | None = None


def log(message: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + message, flush=True)


def update() -> str:
    """One sweep: the documents and their icons. Returns a line for the log."""
    counts = history.write(progress=lambda message: log(f"history: {message}"), out=history.LIVE)
    total, failed = history.icons(history.LIVE, progress=log)
    return (f"{sum(counts.values())} entries in {len(counts)} documents, "
            f"{total} icons ({len(failed)} not found)")


def _loop() -> None:
    next_history = 0.0
    while not _stop.is_set():
        if time.time() >= next_history:
            try:
                log("history: " + update())
                next_history = time.time() + HISTORY_EVERY
            except Exception as error:                      # noqa: BLE001 - try again later
                log(f"history failed: {type(error).__name__}: {error}")
                traceback.print_exc()
                next_history = time.time() + RETRY
        _stop.wait(60)


def start() -> None:
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="gw2ceo-history", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=30)
