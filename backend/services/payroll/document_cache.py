"""Short-lived process-local PDF bytes for authorized preview requests."""
from collections import OrderedDict
from concurrent.futures import Future
from threading import Condition, Lock, Thread
from time import monotonic, perf_counter

from services.payroll.timing import log_timing


class PdfPreviewCache:
    def __init__(self, *, ttl_seconds=60, max_bytes=16 * 1024 * 1024, max_entries=64):
        self.ttl_seconds = ttl_seconds
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.entries = OrderedDict()
        self.size = 0
        self.lock = Lock()
        self.condition = Condition(self.lock)
        self._cleanup_thread = None
        self.inflight = {}

    def _remove(self, key):
        entry = self.entries.pop(key, None)
        if entry:
            self.size -= len(entry[1])

    def _expire(self):
        now = monotonic()
        for key, (expires, _) in list(self.entries.items()):
            if expires <= now:
                self._remove(key)

    def _cleanup_expired(self):
        """Wait for the earliest deadline and exit when the cache is empty."""
        with self.condition:
            while self.entries:
                self._expire()
                if self.entries:
                    deadline = min(expires for expires, _ in self.entries.values())
                    self.condition.wait(timeout=max(0, deadline - monotonic()))
            self._cleanup_thread = None

    def _get_locked(self, key):
        self._expire()
        entry = self.entries.get(key)
        if entry is None:
            return None
        self.entries.move_to_end(key)
        return entry[1]

    def get(self, key):
        with self.lock:
            return self._get_locked(key)

    def _put_locked(self, key, content):
        if not content or len(content) > self.max_bytes:
            return
        self._expire()
        self._remove(key)
        self.entries[key] = (monotonic() + self.ttl_seconds, content)
        self.size += len(content)
        while self.size > self.max_bytes or len(self.entries) > self.max_entries:
            self._remove(next(iter(self.entries)))
        if self.entries and self._cleanup_thread is None:
            self._cleanup_thread = Thread(
                target=self._cleanup_expired,
                name="payroll-pdf-cache-cleanup",
                daemon=True,
            )
            self._cleanup_thread.start()
        else:
            self.condition.notify()

    def put(self, key, content):
        with self.lock:
            self._put_locked(key, content)

    def remember_file(self, key, path):
        """Seed a preview from the rendered file after a successful cloud upload."""
        try:
            with path.open("rb") as source:
                content = source.read(self.max_bytes + 1)
        except OSError:
            return
        if content.startswith(b"%PDF-"):
            self.put(key, content)

    def invalidate(self, key):
        with self.condition:
            self._remove(key)
            # An in-flight fetch must not repopulate an invalidated entry.
            self.inflight.pop(key, None)
            self.condition.notify()

    def load(self, key, loader):
        started = perf_counter()
        with self.lock:
            content = self._get_locked(key)
            if content is not None:
                log_timing("pdf_preview_cache", started, result="hit")
                return content
            future = self.inflight.get(key)
            owns_fetch = future is None
            if owns_fetch:
                future = Future()
                self.inflight[key] = future

        if not owns_fetch:
            content = future.result()
            log_timing("pdf_preview_cache", started, result="shared")
            return content

        try:
            content = loader()
            with self.lock:
                if self.inflight.get(key) is future:
                    self._put_locked(key, content)
                    self.inflight.pop(key)
            future.set_result(content)
        except BaseException as exc:
            with self.lock:
                if self.inflight.get(key) is future:
                    self.inflight.pop(key)
            future.set_exception(exc)
            raise
        log_timing("pdf_preview_cache", started, result="miss")
        return content


preview_cache = PdfPreviewCache()
