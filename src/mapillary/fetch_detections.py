# src/mapillary/fetch_detections.py
from __future__ import annotations
import os
import fiona
import geopandas as gpd

from src.config import GPKG
from src.utils_geo import save_layer

# sous-tâches
from src.mapillary.fetch_mapfeatures import run as run_mapfeatures
from src.mapillary.fetch_detections_px import run as run_det_px
from src.mapillary.fetch_images import run as run_images

try:
    from src.analysis.build_dashboards import run as run_dashboards
except Exception:
    run_dashboards = None

def _layer_exists(path: str, name: str) -> bool:
    try:
        return name in fiona.listlayers(path)
    except Exception:
        return False

def run():
    """
    Orchestration configurable par .env :
      - M2SIG_DET_MODE = mapfeatures | pixels | both   (defaut: mapfeatures)
      - M2SIG_DET_SOURCE_LAYER = mly_images | mly_images_all_recent
        (couche d’images à utiliser pour les pixels)
      - Les autres paramètres (filtres récents, classes, workers, etc.)
        sont lus par fetch_detections_px via .env
    """
    mode = os.getenv("M2SIG_DET_MODE", "mapfeatures").lower()
    src_layer = os.getenv("M2SIG_DET_SOURCE_LAYER", "mly_images")

    # 0) s’assurer qu’on a des images si pixels demandés
    if mode in ("pixels", "both") and not _layer_exists(GPKG, src_layer):
        print(f"[orchestrator] {src_layer} absent → fetch_images")
        run_images()

    # 1) Objets SIG (rapide, géoréférencés)
    if mode in ("mapfeatures", "both"):
        print("[orchestrator] fetch_mapfeatures")
        run_mapfeatures()

    # 2) Pixels récents (QA) si demandé
    if mode in ("pixels", "both"):
        print(f"[orchestrator] fetch_detections_px (source={src_layer})")
        run_det_px(source_layer=src_layer)

        # Vue compat simple (points) depuis mly_detections_px
        if _layer_exists(GPKG, "mly_detections_px"):
            gdf_px = gpd.read_file(GPKG, layer="mly_detections_px")
            cols = [c for c in ("det_id", "image_id", "object_value", "geometry") if c in gdf_px.columns]
            if cols:
                gdf = gdf_px[cols].rename(columns={"det_id": "object_id"}).copy()
                save_layer(gdf, GPKG, "mly_objects")
                print(f"[mly_objects] {len(gdf)} objets (depuis mly_detections_px)")

    # 3) Dashboards si dispo
    if run_dashboards:
        print("[orchestrator] build_dashboards")
        run_dashboards()

    print("[orchestrator] OK")

if __name__ == "__main__":
    run()
