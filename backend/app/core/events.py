"""Realtime change notifications: Postgres NOTIFY -> in-process fan-out to SSE clients.

The worker (a separate process) updates rows; a DB trigger issues NOTIFY with the course id.
One dedicated listener thread per API process holds a single LISTEN connection (NOT taken
from the request pool) and wakes the subscribers of that course. No endpoint polls the DB.

A thread is used on purpose: psycopg's async API does not work on Windows' default
ProactorEventLoop, the sync API works everywhere.
"""
import asyncio
import json
import logging
import threading

import psycopg
from psycopg import sql

log = logging.getLogger(__name__)
CHANNEL = "learning_changes"


class ChangeBus:
    def __init__(self, dsn: str, channel: str = CHANNEL) -> None:
        self._dsn, self._channel = dsn, channel
        self._subs: dict[str, set[asyncio.Queue]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.connected = False

    # ---- lifecycle -------------------------------------------------------------------
    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        if not self._dsn or self._thread is not None:
            return
        self._loop = loop
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="change-bus", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=5)
        self.connected = False

    # ---- subscribers (event-loop thread only) ------------------------------------------
    def subscribe(self, course_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1)  # bursts coalesce into one wake-up
        self._subs.setdefault(course_id, set()).add(q)
        return q

    def unsubscribe(self, course_id: str, q: asyncio.Queue) -> None:
        subs = self._subs.get(course_id)
        if subs is not None:
            subs.discard(q)
            if not subs:
                self._subs.pop(course_id, None)

    def publish(self, course_id: str) -> None:
        for q in list(self._subs.get(course_id, ())):
            try:
                q.put_nowait(True)
            except asyncio.QueueFull:
                pass

    def publish_all(self) -> None:
        for course_id in list(self._subs):
            self.publish(course_id)

    # ---- listener thread -----------------------------------------------------------------
    def _call(self, fn, *args) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:  # loop already closed during shutdown
            pass

    def _handle(self, payload: str) -> None:
        try:
            course_id = json.loads(payload).get("course_id")
        except (ValueError, AttributeError):
            course_id = None
        if course_id:
            self._call(self.publish, str(course_id))
        else:
            self._call(self.publish_all)

    def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                with psycopg.connect(
                    self._dsn, autocommit=True, prepare_threshold=None, connect_timeout=10,
                    keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
                ) as conn:
                    conn.execute(sql.SQL("LISTEN {}").format(sql.Identifier(self._channel)))
                    self.connected = True
                    backoff = 1.0
                    log.info("change bus listening on %s", self._channel)
                    # Anything that changed while we were disconnected is unknown: refresh all.
                    self._call(self.publish_all)
                    while not self._stop.is_set():
                        for note in conn.notifies(timeout=1.0):
                            self._handle(note.payload)
                            if self._stop.is_set():
                                break
            except Exception as exc:  # noqa: BLE001
                log.warning("change bus disconnected: %s (retry in %.0fs)",
                            type(exc).__name__, backoff)
            finally:
                self.connected = False
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 30.0)
