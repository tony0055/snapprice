"""Owner-scoped cache of successful public product observations and the per-run retrieval call context.

Entries hold only the upstream product rows and their original observation time: no question, report,
run ID, token or error. A cache hit is never a new live result; it keeps the time it was first observed.
"""
import copy
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal
from providers.common import failure

TTL_SECONDS = 300
CAPACITY = 64


def utc_now():
    return datetime.now(timezone.utc)


def normalized_query(query):
    return ' '.join(unicodedata.normalize('NFKC', query).lower().split())


class ObservationCache:
    """Bounded TTL map; copies on write and on read so callers never share upstream rows."""
    def __init__(self, ttl=TTL_SECONDS, capacity=CAPACITY, clock=time.monotonic):
        self.ttl = ttl; self.capacity = capacity; self.clock = clock
        self.entries = OrderedDict(); self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            entry = self.entries.get(key)
            if entry is None:
                return None
            stored_at, items, observed_at = entry
            if self.clock() - stored_at >= self.ttl:
                del self.entries[key]
                return None
            return copy.deepcopy(items), observed_at

    def put(self, key, items, observed_at):
        with self.lock:
            self.entries.pop(key, None)
            self.entries[key] = (self.clock(), copy.deepcopy(items), observed_at)
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)


OBSERVATIONS = ObservationCache()


@dataclass(frozen=True)
class RetrievalCall:
    """Injected by the registry for one run: owner partition, per-request budget charge, absolute deadline."""
    owner: str
    charge: Callable[[], None]
    cache: ObservationCache | None = None
    deadline: float | None = None
    clock: Callable[[], float] = time.monotonic
    wall: Callable[[], datetime] = utc_now

    def bounded(self, timeout):
        if self.deadline is None:
            return timeout
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise failure('timeout')
        return tuple(min(part, remaining) for part in timeout)


@dataclass(frozen=True)
class Request:
    provider: str
    query: str
    settings: tuple[tuple[str, str | int], ...]
    timeout: tuple[float, float]
    cacheable: bool = True


@dataclass(frozen=True)
class Observation:
    items: list = field(default_factory=list)
    observed_at: str = ''
    origin: Literal['live', 'cache'] = 'live'


def observe(call, request, fetch):
    """Serve a fresh cached observation, or charge the budget once and perform one outbound request.

    `fetch(query, timeout)` returns the parsed item list or raises a sanitized ResearchError.
    Only non-empty successful results are cached, so a genuine empty may be retried.
    """
    key = None
    if call is not None and call.cache is not None and request.cacheable:
        key = (call.owner, request.provider, normalized_query(request.query), request.settings)
        hit = call.cache.get(key)
        if hit is not None:
            return Observation(hit[0], hit[1], 'cache')
    timeout = call.bounded(request.timeout) if call else request.timeout
    if call is not None:
        call.charge()
    items = fetch(request.query, timeout)
    observed_at = (call.wall if call else utc_now)().astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    if key is not None and items:
        call.cache.put(key, items, observed_at)
    return Observation(items, observed_at, 'live')
