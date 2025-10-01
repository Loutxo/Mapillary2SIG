import requests

BASE = "https://graph.mapillary.com"

class MapillaryClient:
    def __init__(self, token: str):
        if not token:
            raise ValueError("MAPILLARY_TOKEN manquant (voir .env)")
        self.token = token

    def get(self, path: str, params: dict):
        p = {"access_token": self.token}
        p.update(params or {})
        r = requests.get(f"{BASE}/{path.lstrip('/')}", params=p, timeout=60)
        r.raise_for_status()
        return r.json()
