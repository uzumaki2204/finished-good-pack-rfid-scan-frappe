"""Aggregate start-session timings without recording booking or RFID data."""

import json
import time
from contextvars import ContextVar
from threading import Lock


_active = ContextVar("rfid_start_metrics", default=None)


class StartMetrics:
    def __init__(self):
        self.started = time.perf_counter()
        self.values = {}
        self.lock = Lock()

    def add(self, name, elapsed_ms):
        with self.lock:
            self.values[name] = round(self.values.get(name, 0) + elapsed_ms, 2)

    def count(self, name, count):
        with self.lock:
            self.values[name] = self.values.get(name, 0) + count

    def summary(self):
        with self.lock:
            return {"total_ms": round((time.perf_counter() - self.started) * 1000, 2),
                    "stages": dict(self.values)}


def current():
    return _active.get()


def begin():
    metrics = StartMetrics()
    return metrics, _active.set(metrics)


def end(token):
    _active.reset(token)


def log(metrics, logger, label):
    logger.info("%s %s", label, json.dumps(metrics.summary(), separators=(",", ":")))


def elapsed(started):
    return (time.perf_counter() - started) * 1000
