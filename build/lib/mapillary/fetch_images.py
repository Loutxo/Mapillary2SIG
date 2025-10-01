from shapely.geometry import Point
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
            "fields": "id,geometry,captured_at,thumb_256_url,compass_angle,sequence{id}",
            "bbox": BBOX,
            "limit": 1000,
        }
        if after:
            params["after"] = after
        js = cli.get("images", params)
        for it in js.get("data", []):
            coords = (it.get("geometry") or {}).get("coordinates")
            if not coords:
                continue
            lon, lat = coords
            feats.append({
                "image_id": it.get("id"),
                "captured_at": it.get("captured_at"),
                "seq_id": (it.get("sequence") or {}).get("id"),
                "compass": it.get("compass_angle"),
                "url_thumb": it.get("thumb_256_url"),
                "geometry": Point(lon, lat),
            })
        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break
    gdf = gpd.GeoDataFrame(feats, crs="EPSG:4326")
    save_layer(gdf, GPKG, "mly_images")
    print(f"[mly_images] {len(gdf)} images")

if __name__ == "__main__":
    run()
