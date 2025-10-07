# src/mapillary/client.py
from __future__ import annotations
import os, time
from typing import Dict, Any, Iterable, List, Optional
import requests

class MapillaryClient:
    """
    Client minimal Graph API v4
    - base_url par défaut: https://graph.mapillary.com
    - retries expo sur 5xx, 429 (rate-limit) et code Graph -2 (timeout)
    - paginate() suit paging.cursors.after
    """
    def __init__(self, token: str | None = None, base_url: Optional[str] = None,
                 max_retries: int = 6, timeout: int = 60,
                 user_agent: str = "Mapillary2SIG/1.1"):
        token = token or os.getenv("MAPILLARY_TOKEN", "")
        if not token:
            raise ValueError("MAPILLARY_TOKEN manquant")
        env_url = os.getenv("MAPILLARY_URL") or ""
        if "mapillary.com/connect" in env_url:
            env_url = ""  # ne jamais utiliser l'URL d'auth
        self.base_url = (base_url or env_url or "https://graph.mapillary.com").rstrip("/")
        self.token, self.max_retries, self.timeout = token, max_retries, timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "Authorization": f"OAuth {self.token}",
            "User-Agent": user_agent,
        })

    def get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = path if path.startswith(("http://","https://")) else f"{self.base_url}/{path.lstrip('/')}"
        q = dict(params or {})
        delay = 1.0
        for attempt in range(1, self.max_retries + 1):
            r = self.session.get(url, params=q, timeout=self.timeout)

            if r.status_code >= 500:  # 5xx
                if attempt == self.max_retries: r.raise_for_status()
                time.sleep(delay); delay = min(delay*2, 20); continue

            if r.status_code == 429:   # rate-limit
                if attempt == self.max_retries: r.raise_for_status()
                ra = r.headers.get("Retry-After")
                time.sleep(float(ra) if ra else delay); delay = min(delay*2, 20); continue

            if 400 <= r.status_code < 500 and r.status_code != 404:
                try: j = r.json()
                except Exception: j = None
                if isinstance(j, dict) and j.get("error", {}).get("code") == -2 and attempt < self.max_retries:
                    time.sleep(delay); delay = min(delay*2, 20); continue
                r.raise_for_status()

            return r.json()  # OK

    def paginate(self, path: str, params: Dict[str, Any],
                 data_key: str = "data", cursor_key: str = "after") -> Iterable[List[Dict[str, Any]]]:
        cursor: Optional[str] = None
        while True:
            q = dict(params); 
            if cursor: q["after"] = cursor
            js = self.get(path, q)
            if isinstance(js, list):
                page_items = js
            elif isinstance(js, dict) and isinstance(js.get(data_key), list):
                page_items = js[data_key]
            else:
                page_items = []
            yield page_items
            next_cursor = None
            if isinstance(js, dict):
                paging = js.get("paging") or {}
                cursors = paging.get("cursors") or {}
                next_cursor = cursors.get(cursor_key)
            if not next_cursor: break
            cursor = next_cursor
