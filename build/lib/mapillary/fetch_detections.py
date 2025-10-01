from shapely.geometry import shape
import geopandas as gpd

from src.mapillary.client import MapillaryClient
from src.utils_geo import save_layer
from src.config import MAP_TOKEN, BBOX, GPKG

def run():
    cli = MapillaryClient(MAP_TOKEN)
    feats = []
    after = None
    while True:
        params = {
            # Champs soumis à variations selon l'API — on capte l'essentiel
            "fields": "id,geometry,properties,image{id}",
            "bbox": BBOX,
            "limit": 1000,
        }
        if after:
            params["after"] = after
        js = cli.get("map_features", params)
        for it in js.get("data", []):
            geom = it.get("geometry")
            props = it.get("properties", {})
            feats.append({
                "object_id": it.get("id"),
                "image_id": (props.get("image") or {}).get("id"),
                "cls": props.get("value") or props.get("object_value"),
                "conf": props.get("confidence"),
                "geometry": shape(geom) if geom else None,
            })
        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break
    feats = [f for f in feats if f["geometry"] is not None]
    gdf = gpd.GeoDataFrame(feats, crs="EPSG:4326")
    save_layer(gdf, GPKG, "mly_objects")
    print(f"[mly_objects] {len(gdf)} objets")

if __name__ == "__main__":
    run()
