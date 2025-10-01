from collections import defaultdict
from datetime import datetime
from shapely.geometry import LineString
import geopandas as gpd

from src.mapillary.client import MapillaryClient
from src.utils_geo import save_layer
from src.config import MAP_TOKEN, BBOX, GPKG

def run():
    cli = MapillaryClient(MAP_TOKEN)
    seq_pts = defaultdict(list)
    seq_times = defaultdict(list)

    after = None
    while True:
        params = {
            "fields": "id,geometry,captured_at,sequence{id}",
            "bbox": BBOX,
            "limit": 1000,
        }
        if after:
            params["after"] = after
        js = cli.get("images", params)
        data = js.get("data", [])
        for it in data:
            seq = (it.get("sequence") or {}).get("id")
            geom = it.get("geometry", {}).get("coordinates")
            t = it.get("captured_at")
            if seq and geom:
                seq_pts[seq].append(tuple(geom))
                if t:
                    try:
                        seq_times[seq].append(datetime.fromisoformat(t.replace("Z","+00:00")))
                    except Exception:
                        pass
        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break

    rows = []
    for s, pts in seq_pts.items():
        if len(pts) >= 2:
            rows.append({
                "sequence_id": s,
                "capt_first": min(seq_times[s]) if seq_times[s] else None,
                "capt_last":  max(seq_times[s]) if seq_times[s] else None,
                "geometry": LineString(pts)
            })
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    save_layer(gdf, GPKG, "mly_sequences")
    print(f"[mly_sequences] {len(gdf)} séquences")

if __name__ == "__main__":
    run()
