from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import requests


@dataclass
class HttpSettings:
    timeout_seconds: int = 15
    retries: int = 2
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
    cache_ttl_hours: int = 24


class CachedHttpClient:
    def __init__(self, settings: HttpSettings, raw_cache_dir: Path) -> None:
        self.settings = settings
        self.raw_cache_dir = raw_cache_dir
        self.raw_cache_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                "Referer": "https://www.altstu.ru/",
            }
        )

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.raw_cache_dir / f"{digest}.html"

    def _is_cache_fresh(self, cache_file: Path) -> bool:
        if not cache_file.exists():
            return False
        modified = datetime.fromtimestamp(cache_file.stat().st_mtime)
        return datetime.now() - modified < timedelta(hours=self.settings.cache_ttl_hours)

    def fetch_text(self, url: str, refresh: bool = False) -> tuple[Optional[str], Optional[str], bool]:
        cache_file = self._cache_path(url)
        if not refresh and self._is_cache_fresh(cache_file):
            return cache_file.read_text(encoding="utf-8", errors="ignore"), None, True

        last_error = None
        for _ in range(self.settings.retries + 1):
            try:
                response = self.session.get(url, timeout=self.settings.timeout_seconds)
                response.raise_for_status()
                response.encoding = response.encoding or "utf-8"
                text = response.text
                cache_file.write_text(text, encoding="utf-8")
                return text, None, False
            except requests.RequestException as exc:
                last_error = str(exc)
                time.sleep(0.3)

        return None, last_error, False
