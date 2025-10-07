# src/common/config.py
from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Tuple, Optional

from dotenv import load_dotenv

load_dotenv(override=False)

# compat: accepter anciens noms si présents
if os.getenv("BBOX") is None and os.getenv("COMMUNE_BBOX"):
    os.environ["BBOX"] = os.getenv("COMMUNE_BBOX")
if os.getenv("OUT_GPKG") is None and os.getenv("GPKG_PATH"):
    os.environ["OUT_GPKG"] = os.getenv("GPKG_PATH")

@dataclass(frozen=True)
class MapillaryConfig:
    token: str
    bbox: Tuple[float, float, float, float]  # (minx, miny, maxx, maxy)
    out_gpkg: str = os.getenv("OUT_GPKG", "data/uc_mapillary.gpkg")
    # paramètres de robustesse
    max_retries: int = int(os.getenv("HTTP_MAX_RETRIES", "5"))
    backoff_initial: float = float(os.getenv("HTTP_BACKOFF_INITIAL", "1.0"))  # s
    backoff_factor: float = float(os.getenv("HTTP_BACKOFF_FACTOR", "1.8"))
    timeout_s: float = float(os.getenv("HTTP_TIMEOUT_S", "30"))
    state_dir: str = os.getenv("STATE_DIR", "data/.state")

def _parse_bbox(raw: Optional[str]) -> Tuple[float, float, float, float]:
    if not raw:
        raise ValueError(
            "BBOX manquante. Définis BBOX dans .env au format 'minx,miny,maxx,maxy' (EPSG:4326)."
        )
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        raise ValueError("BBOX invalide : attendu 'minx,miny,maxx,maxy'")
    minx, miny, maxx, maxy = map(float, parts)
    if minx >= maxx or miny >= maxy:
        raise ValueError("BBOX invalide : min doit être < max")
    return (minx, miny, maxx, maxy)

def get_cfg() -> MapillaryConfig:
    token = os.getenv("MAPILLARY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("MAPILLARY_TOKEN manquant dans .env")
    bbox = _parse_bbox(os.getenv("BBOX"))
    return MapillaryConfig(token=token, bbox=bbox)
