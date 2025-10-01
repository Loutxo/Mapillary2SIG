from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import Polygon, box

from src.config import GPKG
from src.analysis.themes import OBJECT_TO_THEME, ANOMALY_VALUES, THEMES
from src.utils_geo import save_layer

OUT_DIR = Path("data/outputs")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def _add_theme_col(df: pd.DataFrame, col: str) -> pd.DataFrame:
    df["theme"] = df[col].map(OBJECT_TO_THEME).fillna("Autres")
    return df

def _hexgrid(bounds, size_m=200):
    """
    Crée un hexgrid (approx via carrés -> hex par offset) dans CRS métrique (EPSG:3812).
    """
    minx, miny, maxx, maxy = bounds
    dx = size_m * 0.866  # largeur effective d'un hex
    dy = size_m * 0.75   # hauteur chevauchée
    hexes = []
    y = miny
    row = 0
    while y < maxy + size_m:
        x = minx + (0 if row % 2 == 0 else dx / 2)
        while x < maxx + dx:
            # on utilise un simple carré pour stabilité puis on le garde en "hex-like" (assez pour heatmap)
            poly = box(x, y, x + dx, y + dy)
            hexes.append(poly)
            x += dx
        y += dy
        row += 1
    return gpd.GeoDataFrame(geometry=hexes, crs="EPSG:3812").reset_index(names="hex_id")

def run():
    # --- Lecture des sources
    gdf_feat = gpd.read_file(GPKG, layer="mly_mapfeatures")
    gdf_detx = gpd.read_file(GPKG, layer="mly_detections_px")

    # --- Comptages globaux (CSV)
    df_feat = pd.DataFrame(gdf_feat.drop(columns="geometry")).copy()
    df_feat = _add_theme_col(df_feat, "object_value")
    counts_feat = df_feat.groupby(["theme","object_value"]).size().reset_index(name="count")
    counts_feat.sort_values(["theme","count"], ascending=[True, False]).to_csv(OUT_DIR/"counts_mapfeatures.csv", index=False)

    df_detx = pd.DataFrame(gdf_detx.drop(columns="geometry")).copy()
    df_detx = _add_theme_col(df_detx, "object_value")
    counts_det = df_detx.groupby(["theme","object_value"]).size().reset_index(name="count")
    counts_det.sort_values(["theme","count"], ascending=[True, False]).to_csv(OUT_DIR/"counts_detections.csv", index=False)

    # --- Anomalies (détections) : sous-ensemble par classes “anomalie”
    anomalies = gdf_detx[gdf_detx["object_value"].isin(ANOMALY_VALUES)].copy()
    save_layer(anomalies, GPKG, "anomalies_points")  # points = géo des images (porteuses)

    # --- Hotspots par thème (MapFeatures géo)
    if len(gdf_feat):
        feat_m = gdf_feat.to_crs("EPSG:3812")
        feat_m["theme"] = feat_m["object_value"].map(OBJECT_TO_THEME).fillna("Autres")

        # Grille commune
        grid = _hexgrid(feat_m.total_bounds, size_m=200)

        for theme in THEMES.keys():
            sub = feat_m[feat_m["theme"] == theme]
            if sub.empty:
                continue
            join = gpd.sjoin(grid, sub[["geometry"]], how="left", predicate="intersects")
            agg = join.groupby("hex_id").size().reset_index(name="count")
            out = grid.merge(agg, on="hex_id", how="left").fillna({"count": 0})
            out = out[out["count"] > 0]
            save_layer(out.to_crs("EPSG:4326"), GPKG, f"hotspots_{theme.replace(' ','_').lower()}")

    print("[dashboards] OK → CSV: data/outputs/*.csv, GPKG layers: anomalies_points + hotspots_*")

if __name__ == "__main__":
    run()
