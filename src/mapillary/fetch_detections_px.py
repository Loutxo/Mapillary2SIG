# src/mapillary/fetch_detections_px.py
from __future__ import annotations
import json, os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any

import pandas as pd
import geopandas as gpd
from shapely.geometry import Polygon, shape

from src.mapillary.client import MapillaryClient
from src.config import MAP_TOKEN, GPKG
from src.utils_geo import save_layer

# ------- paramètres via .env -------
OBJECT_VALUES = [v for v in os.getenv(
    "M2SIG_OBJECT_VALUES",
    ",".join([
        # Signalisation / marquages
        "object--traffic-sign","object--traffic-light","object--road-marking","object--crosswalk-plain",
        # Voirie
        "object--pothole","object--manhole","object--drain","object--speed-bump","object--curb",
        # Propreté
        "object--trash-can","object--dumpster","object--waste-container","object--garbage-bag","object--litter",
        # Mobilier / éclairage
        "object--bench","object--bollard","object--street-light","object--pole","object--bus-stop","object--fence",
        # Végétation
        "object--tree","object--bush","object--vegetation","object--grass","object--plant",
    ])
).split(",") if v]

DET_WORKERS     = int(os.getenv("M2SIG_DET_WORKERS", "6"))
DET_MAX_IMAGES  = int(os.getenv("M2SIG_DET_MAX_IMAGES", "5000"))

# Pixels : ne traiter que des images très récentes (QA)
DET_RECENT_ONLY = os.getenv("M2SIG_DET_RECENT_ONLY", "1") == "1"
#  - depuis le début du mois courant (current_month) ou une fenêtre glissante en jours (days)
DET_SINCE_MODE  = os.getenv("M2SIG_DET_SINCE_MODE", "current_month")  # current_month | days
DET_SINCE_DAYS  = int(os.getenv("M2SIG_DET_SINCE_DAYS", "30"))

def _since_ts() -> pd.Timestamp:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if DET_SINCE_MODE == "days":
        return pd.Timestamp(now - timedelta(days=DET_SINCE_DAYS), tz="UTC")
    # default: début du mois courant
    first_this = now.replace(day=1, hour=0, minute=0, second=0)
    return pd.Timestamp(first_this, tz="UTC")

def _combine_ts(df: gpd.GeoDataFrame) -> pd.Series:
    """Combine les champs temps possibles en un seul timestamp UTC (captured > created)."""
    ts = None
    for name in ("captured_at_str", "captured_at", "created_at_str", "created_at"):
        if name in df.columns:
            ser = pd.to_datetime(df[name], errors="coerce", utc=True)
            ts = ser if ts is None else ts.fillna(ser)
    if ts is None:
        ts = pd.Series([pd.NaT] * len(df))
    return ts

def _parse_px_geometry(geom):
    try:
        if isinstance(geom, dict):
            g = shape(geom)
            if isinstance(g, Polygon):
                minx, miny, maxx, maxy = g.bounds
                return g.wkt, f"{minx:.6f},{miny:.6f},{maxx:.6f},{maxy:.6f}"
    except Exception:
        pass
    return None, None

def _fetch_one_image(cli: MapillaryClient, image_id: str, obj_values_param: str) -> List[Dict[str, Any]]:
    rows = []
    after = None
    while True:
        params = {
            "fields": "id,object_value,geometry,created_at",
            "object_values": obj_values_param,
            "limit": 200,
        }
        if after:
            params["after"] = after
        js = cli.get(f"{image_id}/detections", params)
        data = js.get("data", [])
        for it in data:
            px_raw = it.get("geometry")
            px_wkt_norm, px_bbox_norm = _parse_px_geometry(px_raw)
            if not isinstance(px_raw, (str, bytes)):
                try:
                    px_raw = json.dumps(px_raw, ensure_ascii=False)
                except Exception:
                    px_raw = None
            rows.append({
                "det_id": it.get("id"),
                "image_id": image_id,
                "object_value": it.get("object_value"),
                "created_at": it.get("created_at"),
                "px_wkt_norm": px_wkt_norm,
                "px_bbox_norm": px_bbox_norm,
                "px_geometry_raw": px_raw,
            })
        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break
    return rows

def run(source_layer: str = "mly_images"):
    # 0) lire la source d’images (dédupliquées) écrite par fetch_images
    imgs = gpd.read_file(GPKG, layer=source_layer)
    if len(imgs) == 0:
        print(f"[mly_detections_px] aucun point image dans {source_layer} → arrêt")
        save_layer(gpd.GeoDataFrame(geometry=[], crs="EPSG:4326"), GPKG, "mly_detections_px")
        return

    # 1) filtrer: seulement images très récentes si demandé
    if DET_RECENT_ONLY:
        imgs = imgs.copy()
        imgs["ts"] = _combine_ts(imgs)
        since = _since_ts()
        imgs = imgs[imgs["ts"] >= since]
        print(f"[mly_detections_px] filtre récent: {DET_SINCE_MODE} → since={since.isoformat()}, images gardées={len(imgs)}")

    if len(imgs) == 0:
        save_layer(gpd.GeoDataFrame(geometry=[], crs="EPSG:4326"), GPKG, "mly_detections_px")
        print("[mly_detections_px] 0 image à traiter après filtre récent")
        return

    # 2) borner le volume + préparer la liste d’images
    image_ids = imgs["image_id"].dropna().astype(str).unique().tolist()
    if DET_MAX_IMAGES and len(image_ids) > DET_MAX_IMAGES:
        image_ids = image_ids[:DET_MAX_IMAGES]
    print(f"[mly_detections_px] images à traiter: {len(image_ids)} (source={source_layer}, workers={DET_WORKERS})")

    cli = MapillaryClient(MAP_TOKEN)
    obj_values_param = ",".join(OBJECT_VALUES)

    # 3) parallélisation par image
    rows_all: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=DET_WORKERS) as ex:
        futs = {ex.submit(_fetch_one_image, cli, img_id, obj_values_param): img_id for img_id in image_ids}
        done = 0
        for fut in as_completed(futs):
            done += 1
            try:
                rows_all.extend(fut.result())
            except Exception as e:
                print(f"[warn] image {futs[fut]}: {e}")
            if done % 100 == 0:
                print(f"[mly_detections_px] progress: {done}/{len(image_ids)} images")

    # 4) ancrage géo = géom de l’image
    df = pd.DataFrame(rows_all)
    if len(df) == 0:
        save_layer(gpd.GeoDataFrame(geometry=[], crs="EPSG:4326"), GPKG, "mly_detections_px")
        print("[mly_detections_px] 0 détection")
        return

    gdf_img = imgs[["image_id", "geometry"]].copy()
    gdf = df.merge(gdf_img, on="image_id", how="left")
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")

    save_layer(gdf, GPKG, "mly_detections_px")
    print(f"[mly_detections_px] {len(gdf)} détections (pixels) → {GPKG}::mly_detections_px")

if __name__ == "__main__":
    run()
