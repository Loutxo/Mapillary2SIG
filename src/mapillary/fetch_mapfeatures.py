from __future__ import annotations
import geopandas as gpd
from shapely.geometry import shape
from datetime import datetime

from src.mapillary.client import MapillaryClient
from src.config import MAP_TOKEN, BBOX, GPKG
from src.utils_geo import save_layer

# Champs minimaux stables (on évite de surcharger)
FIELDS_PRIMARY = "id,geometry,object_value,first_seen_at,last_seen_at"
FIELDS_FALLBACK = "id,geometry,object_value"

def run():
    cli = MapillaryClient(MAP_TOKEN)
    rows = []
    after = None
    fields = FIELDS_PRIMARY
    used_fallback = False

    while True:
        params = {"fields": fields, "bbox": BBOX, "limit": 500}
        if after:
            params["after"] = after
        try:
            js = cli.get("map_features", params)
        except Exception:
            if fields != FIELDS_FALLBACK and not used_fallback:
                fields = FIELDS_FALLBACK
                used_fallback = True
                continue
            raise

        data = js.get("data", [])
        for it in data:
            geom = it.get("geometry")
            if not geom:
                continue
            try:
                g = shape(geom)
            except Exception:
                continue

            rows.append({
                "feat_id": it.get("id"),
                "object_value": it.get("object_value"),
                "first_seen_at": it.get("first_seen_at"),
                "last_seen_at": it.get("last_seen_at"),
                "geometry": g,
            })

        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break

    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    save_layer(gdf, GPKG, "mly_mapfeatures")
    print(f"[mly_mapfeatures] {len(gdf)} objets (SIG) → {GPKG}::mly_mapfeatures")

if __name__ == "__main__":
    run()
