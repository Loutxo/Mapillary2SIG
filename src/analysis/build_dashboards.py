# -*- coding: utf-8 -*-
"""
Dashboards : agrégations simples + hotspots par thèmes.
Robuste aux colonnes manquantes et aux couches vides.
- Unifie le nom de classe d'objet en 'object_value' si besoin
- Ne plante pas si mly_detections_px est vide/inexistant
- Sauvegarde des CSV + couches GPKG 'anomalies_points' et 'hotspots_<theme>'
"""
from __future__ import annotations
from pathlib import Path
import os

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import Polygon, box

import fiona

# Thèmes pré-existants dans ton repo
from src.analysis.themes import OBJECT_TO_THEME, ANOMALY_VALUES, THEMES

OUT_DIR = Path("data/outputs")
OUT_DIR.mkdir(parents=True, exist_ok=True)

from dotenv import load_dotenv, find_dotenv

def _load_env() -> None:
    dotenv_path = find_dotenv(usecwd=True)
    print(f"[env] .env: {dotenv_path or '(non trouvé)'}")
    load_dotenv(dotenv_path=dotenv_path or None, override=False)


def _gpkg() -> str:
    return os.getenv("GPKG_PATH", "data/uc_mapillary.gpkg")

def _layers(path: str):
    try:
        return set(fiona.listlayers(path))
    except Exception:
        return set()

def _pick_object_col(df: pd.DataFrame) -> pd.DataFrame:
    """
    Unifie la colonne 'object_value'. Accepte les variantes:
    - object_value (déjà bon)
    - value / class / cls / label
    - pour les détections pixels : peut nécessiter de dériver depuis métadonnées si dispo
    """
    if df is None or df.empty:
        return df
    if "object_value" in df.columns:
        return df
    for cand in ["value", "class", "cls", "label"]:
        if cand in df.columns:
            df = df.rename(columns={cand: "object_value"})
            return df
    # sinon, crée la colonne vide (évite KeyError plus tard)
    df["object_value"] = np.nan
    return df

def _read_layer(path: str, layer: str) -> gpd.GeoDataFrame | None:
    if layer not in _layers(path):
        return None
    gdf = gpd.read_file(path, layer=layer)
    return gdf

def _hex_grid(bbox: list[float], size_m: float = 200) -> gpd.GeoDataFrame:
    """Grille hexagonale grossière pour hotspots (EPSG:3857)."""
    minx, miny, maxx, maxy = bbox
    extent = gpd.GeoSeries([box(minx, miny, maxx, maxy)], crs="EPSG:4326").to_crs("EPSG:3857").total_bounds
    xmin, ymin, xmax, ymax = extent
    dx = size_m * 3**0.5
    dy = size_m * 1.5
    polys = []
    row = 0
    y = ymin
    while y < ymax + dy:
        x = xmin + (0 if row % 2 == 0 else dx / 2)
        while x < xmax + dx:
            cx, cy = x, y
            pts = [(cx + size_m*np.cos(t), cy + size_m*np.sin(t)) for t in np.linspace(0, 2*np.pi, 7)]
            polys.append(Polygon(pts))
            x += dx
        row += 1
        y += dy
    g = gpd.GeoDataFrame({"hex_id": range(len(polys))}, geometry=polys, crs="EPSG:3857")
    return g

def run() -> None:
    _load_env()
    gpkg = _gpkg()
    bbox_env = os.getenv("BBOX") or os.getenv("COMMUNE_BBOX")
    if not bbox_env:
        raise SystemExit("BBOX/COMMUNE_BBOX manquant dans .env")
    bbox = [float(x) for x in bbox_env.split(",")]

    # --- Chargement des couches (tolérant aux absences)
    feat = _read_layer(gpkg, "mly_mapfeatures")
    detx = _read_layer(gpkg, "mly_detections_px")

    if feat is None and detx is None:
        print("[dashboards] Aucune donnée (mly_mapfeatures / mly_detections_px). Rien à faire.")
        return

    # --- Normalisation du nom de classe d'objet
    if feat is not None:
        feat = _pick_object_col(feat)
    if detx is not None:
        detx = _pick_object_col(detx)

    # --- Points d'anomalies (selon liste ANOMALY_VALUES)
    anomalies_frames = []
    if feat is not None and "object_value" in feat.columns:
        anomalies_frames.append(feat[feat["object_value"].isin(ANOMALY_VALUES)][["object_value", "geometry"]])
    if detx is not None and "object_value" in detx.columns:
        anomalies_frames.append(detx[detx["object_value"].isin(ANOMALY_VALUES)][["object_value", "geometry"]])

    if anomalies_frames:
        anomalies = pd.concat(anomalies_frames, ignore_index=True)
        gdf_anom = gpd.GeoDataFrame(anomalies, geometry="geometry", crs="EPSG:4326")
        gdf_anom.to_file(gpkg, layer="anomalies_points", driver="GPKG")
        gdf_anom.to_crs("EPSG:3857")[["object_value", "geometry"]].to_file(
            OUT_DIR / "anomalies_points.gpkg", layer="anomalies_points", driver="GPKG"
        )
        gdf_anom.drop(columns="geometry").to_csv(OUT_DIR / "anomalies_points.csv", index=False)
        print(f"[dashboards] anomalies_points: {len(gdf_anom)}")
    else:
        print("[dashboards] aucune anomalie détectée")

    # --- Hotspots par thèmes (à partir de mapfeatures de préférence)
    base = feat if (feat is not None and not feat.empty) else detx
    if base is None or base.empty:
        print("[dashboards] Pas de base pour hotspots (mapfeatures/detections vides).")
        print("[dashboards] OK (rien à agréger).")
        return

    base = _pick_object_col(base)
    base["theme"] = base["object_value"].map(OBJECT_TO_THEME).fillna("Autres")

    grid = _hex_grid(bbox, size_m=200)

    # On intersecte par thème
    base_m = base.to_crs("EPSG:3857")
    grid_m = grid  # déjà en 3857

    themes = list(THEMES.keys())
    for theme in themes:
        sub = base_m[base_m["theme"] == theme]
        if sub.empty:
            continue
        join = gpd.sjoin(grid_m, sub[["geometry"]], how="left", predicate="intersects")
        agg = join.groupby("hex_id").size().reset_index(name="count")
        out = grid_m.merge(agg, on="hex_id", how="left").fillna({"count": 0})
        out = out[out["count"] > 0]
        if out.empty:
            continue
        out = out.to_crs("EPSG:4326")
        layer_name = f"hotspots_{theme.replace(' ','_').lower()}"
        out.to_file(gpkg, layer=layer_name, driver="GPKG")

    print("[dashboards] OK → CSV: data/outputs/*.csv, GPKG: anomalies_points + hotspots_*")

if __name__ == "__main__":
    run()
