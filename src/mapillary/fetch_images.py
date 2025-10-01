# src/mapillary/fetch_images.py
from __future__ import annotations
from typing import Tuple, List, Dict, Any
from datetime import datetime, timezone, timedelta
import os

import pandas as pd
import geopandas as gpd
from shapely.geometry import Point

from src.mapillary.client import MapillaryClient
from src.config import MAP_TOKEN, BBOX, GPKG
from src.utils_geo import save_layer

# --------- paramètres ----------
PAGE_LIMIT = 500              # cap API
MAX_DEPTH = 5                 # tuilage max (quadtree)
RECENT_DAYS = int(os.getenv("M2SIG_RECENT_DAYS", "30"))  # fenêtre glissante
DEDUP_M = float(os.getenv("M2SIG_DEDUP_M", "50"))        # maille pour dédup (mètres)
SAVE_ALL = os.getenv("M2SIG_SAVE_ALL_RECENT", "0") == "1"  # sauvegarder aussi toutes les images récentes (non dédupliquées)

# --------- utils ----------
def _recent_window_utc(days: int) -> tuple[str, str]:
    """Fenêtre glissante [now-days, now] en ISO8601 UTC."""
    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(days=days)
    return start.isoformat().replace("+00:00", "Z"), end.isoformat().replace("+00:00", "Z")

def _parse_bbox(s: str) -> Tuple[float, float, float, float]:
    a = [float(x.strip()) for x in str(s).split(",")]
    if len(a) != 4:
        raise ValueError("BBOX doit être 'minx,miny,maxx,maxy'")
    return a[0], a[1], a[2], a[3]

def _split_bbox(minx, miny, maxx, maxy):
    mx = (minx + maxx) / 2.0
    my = (miny + maxy) / 2.0
    return [
        (minx, miny, mx,   my),
        (mx,   miny, maxx, my),
        (minx, my,   mx,   maxy),
        (mx,   my,   maxx, maxy),
    ]

def _get_seq_id(seq_raw):
    if isinstance(seq_raw, dict):
        return seq_raw.get("id")
    return seq_raw

def _fetch_one_bbox(cli: MapillaryClient, bb: Tuple[float,float,float,float],
                    start_iso: str, end_iso: str) -> tuple[list[dict], bool, int]:
    """Retourne (rows, hit_cap, pages) pour un bbox"""
    minx, miny, maxx, maxy = bb
    rows: List[Dict[str,Any]] = []
    pages = 0
    after = None
    while True:
        params = {
            "fields": "id,geometry,captured_at,created_at,sequence",
            "bbox": f"{minx},{miny},{maxx},{maxy}",
            "limit": PAGE_LIMIT,
            "image_type": "regular",
            # filtre temporel: fenêtre glissante
            "start_captured_at": start_iso,
            "end_captured_at":   end_iso,
        }
        if after:
            params["after"] = after
        js = cli.get("images", params)
        data = js.get("data", [])
        pages += 1

        for it in data:
            coords = (it.get("geometry") or {}).get("coordinates")
            if not coords:
                continue
            cap = it.get("captured_at")
            cre = it.get("created_at")
            ts  = cap or cre  # fallback: si captured_at manque
            rows.append({
                "image_id": it.get("id"),
                "sequence_id": _get_seq_id(it.get("sequence")),
                "captured_at": ts,    # on garde la chaîne brute
                "created_at":  cre,
                "geometry": Point(coords[0], coords[1]),
            })

        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break

    hit_cap = (pages == 1 and len(rows) == PAGE_LIMIT)
    return rows, hit_cap, pages

# --------- main ----------
def run():
    cli = MapillaryClient(MAP_TOKEN)
    minx, miny, maxx, maxy = _parse_bbox(BBOX)
    start_iso, end_iso = _recent_window_utc(RECENT_DAYS)

    # Quadtree sur pile
    stack = [(minx, miny, maxx, maxy, 0)]
    seen = set()
    out_rows: List[Dict[str,Any]] = []
    total_pages = 0
    tiles = 0

    while stack:
        a, b, c, d, depth = stack.pop()
        tiles += 1
        rows, hit_cap, pages = _fetch_one_bbox(cli, (a, b, c, d), start_iso, end_iso)
        total_pages += pages

        # dédup simple d'ID (au cas de chevauchements de tuiles)
        for r in rows:
            if r["image_id"] in seen:
                continue
            seen.add(r["image_id"])
            out_rows.append(r)

        # si cap atteint et qu'on peut sous-diviser: split en 4
        if hit_cap and depth < MAX_DEPTH:
            for sub in _split_bbox(a, b, c, d):
                stack.append((*sub, depth + 1))

    # DataFrame initial (WGS84)
    gdf = gpd.GeoDataFrame(out_rows, crs="EPSG:4326")

    # Forcer la conversion en datetime, les erreurs deviendront NaT (Not a Time)
    gdf["captured_at"] = pd.to_datetime(gdf["captured_at"], errors="coerce", utc=True)
    
    save_layer(gdf, GPKG, "mly_images")
    print(f"[mly_images] {len(gdf)} images uniques, tiles={tiles}, pages={total_pages}")

    # Sauvegarde brute optionnelle (toutes images du mois glissant)
    if SAVE_ALL:
        save_layer(gdf, GPKG, "mly_images_all_recent")

    # ---------- DÉDUP: 1 image la plus récente par maille DEDUP_M ----------
    # 1) reprojection métrique
    gdf_m = gdf.to_crs("EPSG:3812")

    # 2) timestamp utilisable pour tri (captured_at OU created_at)
    ts = pd.to_datetime(gdf["captured_at"], errors="coerce", utc=True)
    if "created_at" in gdf.columns:
        ts = ts.fillna(pd.to_datetime(gdf["created_at"], errors="coerce", utc=True))
    gdf_m["ts"] = ts

    # 3) index de maille (grille carrée simple)
    gdf_m["cx"] = (gdf_m.geometry.x // DEDUP_M).astype("int64")
    gdf_m["cy"] = (gdf_m.geometry.y // DEDUP_M).astype("int64")

    # 4) garder par maille l’image la plus récente
    gdf_m = gdf_m.sort_values("ts", ascending=False)
    gdf_m = gdf_m.drop_duplicates(subset=["cx","cy"], keep="first")

    # 5) retour WGS84 + nettoyage
    keep_cols = [c for c in ["image_id","sequence_id","captured_at","created_at"] if c in gdf.columns]
    gdf_out = gpd.GeoDataFrame(gdf_m[keep_cols + ["geometry"]].to_crs("EPSG:4326"), crs="EPSG:4326")

    save_layer(gdf_out, GPKG, "mly_images")
    print(f"[mly_images] {len(gdf_out)} images (1 par ~{int(DEDUP_M)} m), tiles={tiles}, pages={total_pages}, window={start_iso}→{end_iso}, SAVE_ALL={SAVE_ALL}")

if __name__ == "__main__":
    run()
