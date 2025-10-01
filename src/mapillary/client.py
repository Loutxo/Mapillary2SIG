# src/mapillary/client.py (remplace la méthode get)
import os, time, requests

class MapillaryClient:
    def __init__(self, token: str, base_url: str | None = None, max_retries: int = 5, timeout: int = 60):
        self.token = token
        self.base_url = base_url or os.getenv("MAPILLARY_URL", "https://graph.mapillary.com")
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "Authorization": f"OAuth {self.token}",
            "User-Agent": "Mapillary2SIG/1.0"
        })

    def get(self, path: str, params: dict | None = None):
        url = f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"
        qp = dict(params or {})
        delay = 1.0
        for attempt in range(1, self.max_retries + 1):
            r = self.session.get(url, params=qp, timeout=self.timeout)
            # 5xx → retry
            if r.status_code >= 500:
                if attempt == self.max_retries:
                    raise requests.HTTPError(f"{r.status_code} {r.reason}: {r.text}", response=r)
                time.sleep(delay); delay = min(delay * 2, 16); continue
            # 4xx → si timeout code -2 (Graph), on retry
            if 400 <= r.status_code < 500 and r.status_code != 404:
                try:
                    j = r.json()
                except Exception:
                    j = None
                if j and j.get("error", {}).get("code") == -2:
                    if attempt == self.max_retries:
                        raise requests.HTTPError(f"{r.status_code} {r.reason}: {j}", response=r)
                    time.sleep(delay); delay = min(delay * 2, 16); continue
                # autre 4xx → lève avec détail
                raise requests.HTTPError(f"{r.status_code} {r.reason}: {j or r.text}", response=r)
            r.raise_for_status()
            return r.json()
