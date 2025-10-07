# src/common/http.py
from __future__ import annotations
import os, time, threading
from typing import Dict, Optional
import requests

from .config import get_cfg

_lock = threading.Lock()

class HttpClient:
    def __init__(self):
        self.cfg = get_cfg()
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"OAuth {self.cfg.token}",
            "User-Agent": "Mapillary2SIG/1.0",
        })

    def _sleep_backoff(self, attempt: int, retry_after: Optional[float]):
        if retry_after and retry_after > 0:
            time.sleep(retry_after)
            return
        delay = self.cfg.backoff_initial * (self.cfg.backoff_factor ** (attempt - 1))
        time.sleep(delay)

    def get_json(self, url: str, params: Dict) -> Dict:
        """
        GET JSON avec retries exponentiels sur 429/5xx, respect de Retry-After.
        """
        attempts = 0
        while True:
            attempts += 1
            try:
                r = self.session.get(url, params=params, timeout=self.cfg.timeout_s)
            except requests.RequestException as e:
                if attempts <= self.cfg.max_retries:
                    self._sleep_backoff(attempts, None)
                    continue
                raise e

            # 2xx
            if 200 <= r.status_code < 300:
                return r.json()

            # gestion 429/5xx
            if r.status_code in (429, 500, 502, 503, 504) and attempts <= self.cfg.max_retries:
                retry_after = None
                ra = r.headers.get("Retry-After")
                if ra:
                    try:
                        retry_after = float(ra)
                    except ValueError:
                        retry_after = None
                self._sleep_backoff(attempts, retry_after)
                continue

            # autre erreur → raise détaillé
            try:
                payload = r.json()
            except Exception:
                payload = {"text": r.text}
            raise RuntimeError(f"HTTP {r.status_code} on {url} params={params} payload={payload}")

    # ——— utilitaires de reprise (cursor) ———
    def _cursor_path(self, name: str) -> str:
        os.makedirs(self.cfg.state_dir, exist_ok=True)
        return os.path.join(self.cfg.state_dir, f"{name}.cursor")

    def load_cursor(self, name: str) -> Optional[str]:
        path = self._cursor_path(name)
        with _lock:
            if os.path.exists(path):
                return open(path, "r", encoding="utf-8").read().strip() or None
        return None

    def save_cursor(self, name: str, cursor: Optional[str]):
        if cursor is None:
            return
        path = self._cursor_path(name)
        with _lock:
            with open(path, "w", encoding="utf-8") as f:
                f.write(cursor)
