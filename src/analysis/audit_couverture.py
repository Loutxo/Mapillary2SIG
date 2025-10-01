# src/analysis/audit_couverture.py
from __future__ import annotations
import os
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.ops import unary_union

# ---- Config ----
try:
    from src.config import GPKG
except Exception:
    GPKG = "uc_mapillary.gpkg"

VOIRIE_GPKG  = os.getenv("VOIRIE_GPKG", "data/input/voirie_uc.gpkg")
VOIRIE_LAYER = os.getenv("VOIRIE_LAYER", "highway_uc")

CRS_METRIC  = "EPSG:3812"                   # Belgique
NEAR_IMG_M  = int(os.getenv("M2SIG_NEAR_M", "25"))    # rayon de couverture autour d'une image
RECENT_DAYS = int(os.getenv("M2SIG_RECENT_DAYS", "30"))
MIN_SEG_M   = float(os.getenv("M2SIG_MIN_SEG_M", "0"))  # longueur min pour sortir (0 = tout)

def _list_layers(path: str) -> list[str]:
    import fiona
    try:
        return list(fiona.listlayers(path))
    except Exception:
        return []

def _read_layer(path: str, layer: str) -> gpd.GeoDataFrame:
    if not os.path.exists(path) or layer not in _list_layers(path):
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    return gpd.read_file(path, layer=layer)

def _save(gdf: gpd.GeoDataFrame, layer: str):
    try:
        from src.utils_geo import save_layer
        save_layer(gdf, GPKG, layer)
    except Exception:
        gdf.to_file(GPKG, layer=layer, driver="GPKG")

def run():
    # 1) Charger voirie et images récentes (déjà dédupliquées)
    voirie = _read_layer(VOIRIE_GPKG, VOIRIE_LAYER)
    if len(voirie) == 0:
        # fallback: essayer dans le GPKG principal
        for lyr in ("highway_uc","voirie_uc","roads"):
            voirie = _read_layer(GPKG, lyr)
            if len(voirie): break
    if len(voirie) == 0:
        raise RuntimeError("Aucune couche voirie trouvée.")

    imgs = _read_layer(GPKG, "mly_images")
    if len(imgs) == 0:
        raise RuntimeError("mly_images est vide (lance d'abord fetch_images).")

    # 2) Harmonisation CRS
    v_m = voirie.to_crs(CRS_METRIC)
    i_m = imgs.to_crs(CRS_METRIC)

    # 3) Nettoyage / date
    if "captured_at" in i_m.columns:
        i_m["captured_at"] = pd.to_datetime(i_m["captured_at"], errors="coerce", utc=True)
    if "created_at" in i_m.columns:
        i_m["created_at"] = pd.to_datetime(i_m["created_at"], errors="coerce", utc=True)
    i_m["any_ts"] = i_m.get("captured_at")
    if "created_at" in i_m.columns:
        i_m["any_ts"] = i_m["any_ts"].fillna(i_m["created_at"])

    # 4) Fenêtre récente (glissante)
    since = pd.Timestamp(datetime.now(timezone.utc) - timedelta(days=RECENT_DAYS))
    i_recent = i_m[i_m["any_ts"] >= since].copy()

    # 5) Longueurs + filtre longueur minimale
    v_m["len_m"] = v_m.geometry.length
    if MIN_SEG_M > 0:
        v_m = v_m[v_m["len_m"] >= MIN_SEG_M].copy()

    # 6) Couverture récente = union tampon des images récentes
    if len(i_recent):
        cover_union = unary_union([g.buffer(NEAR_IMG_M) for g in i_recent.geometry if g is not None])
    else:
        cover_union = None

    if cover_union and not cover_union.is_empty:
        inter = v_m.geometry.intersection(cover_union)
        v_m["covered_recent_m"] = inter.length
    else:
        v_m["covered_recent_m"] = 0.0

    with np.errstate(divide="ignore", invalid="ignore"):
        pct = 100.0 * (v_m["covered_recent_m"] / v_m["len_m"])
    v_m["pct_couv_recent"] = np.where(np.isfinite(pct), pct, 0.0).round(1)

    # 7) Dernière photo récente par tronçon (max ts dans un buffer NEAR_IMG_M)
    v_buf = v_m.copy()
    v_buf.geometry = v_buf.geometry.buffer(NEAR_IMG_M)
    if len(i_recent):
        join = gpd.sjoin(i_recent[["geometry","any_ts"]], v_buf[["geometry"]], how="inner", predicate="intersects")
        agg  = join.groupby("index_right")["any_ts"].max()
        v_m.loc[agg.index, "derniere_photo_recent"] = agg.values
    else:
        v_m["derniere_photo_recent"] = pd.NaT

    v_m["visited_recent"] = v_m["derniere_photo_recent"].notna()

    # 8) Sorties
    audit_recent = v_m.drop(columns=["len_m","covered_recent_m"], errors="ignore").to_crs("EPSG:4326")
    zones = audit_recent[~audit_recent["visited_recent"]].copy()

    _save(audit_recent, "audit_rues_recent")
    _save(zones, "zones_a_capturer")

    print(f"[audit_rues_recent] {len(audit_recent)} tronçons (≤ {RECENT_DAYS} jours, rayon={NEAR_IMG_M} m)")
    print(f"[zones_a_capturer]  {len(zones)} tronçons à planifier")

if __name__ == "__main__":
    run()
