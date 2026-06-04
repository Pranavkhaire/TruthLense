"""Small thread-safe TTL cache used for network responses and analyses."""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional


class TTLCache:
    def __init__(self, ttl_seconds: int = 900) -> None:
        self.ttl_seconds = ttl_seconds
        self._values: Dict[str, Any] = {}
        self._expires: Dict[str, float] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        now = time.time()
        with self._lock:
            exp = self._expires.get(key)
            if exp is None:
                return None
            if exp <= now:
                self._values.pop(key, None)
                self._expires.pop(key, None)
                return None
            return self._values.get(key)

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        ttl = ttl_seconds or self.ttl_seconds
        with self._lock:
            self._values[key] = value
            self._expires[key] = time.time() + ttl

    def size(self) -> int:
        self.compact()
        with self._lock:
            return len(self._values)

    def compact(self) -> None:
        now = time.time()
        with self._lock:
            expired = [key for key, exp in self._expires.items() if exp <= now]
            for key in expired:
                self._expires.pop(key, None)
                self._values.pop(key, None)
