"""Wait in memory until a job is due. Subclasses restore their work from Postgres."""
from datetime import datetime, timezone
from threading import Condition


class DeadlineQueue:
    def __init__(self, *, google_dns=False):
        self.google_dns = google_dns
        self.deadlines = {}
        self.signal = Condition()
        self.closed = False

    def now(self):
        return datetime.now(timezone.utc)

    def schedule(self, key, due):
        with self.signal:
            self.deadlines[key] = min(due, self.deadlines.get(key, due))
            self.signal.notify()

    def cancel(self, key):
        with self.signal:
            self.deadlines.pop(key, None)
            self.signal.notify()

    def process(self, key):
        raise NotImplementedError

    def run_due(self):
        with self.signal:
            if self.closed or not self.deadlines:
                return False
            key = min(self.deadlines, key=self.deadlines.get)
            if self.deadlines[key] > self.now():
                return False
            del self.deadlines[key]
        self.process(key)
        return True

    def run(self):
        while True:
            with self.signal:
                if self.closed:
                    return
                due = min(self.deadlines.values(), default=None)
                if due is None:
                    self.signal.wait()
                    continue
                delay = (due - self.now()).total_seconds()
                if delay > 0:
                    self.signal.wait(timeout=delay)
                    continue
            self.run_due()

    def close(self):
        with self.signal:
            self.closed = True
            self.signal.notify()
