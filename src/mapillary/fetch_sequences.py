# src/mapillary/fetch_sequences.py
from collections import defaultdict
from datetime import datetime
from shapely.geometry import LineString
import geopandas as gpd

from src.mapillary.client import MapillaryClient
from src.utils_geo import save_layer
from src.config import MAP_TOKEN, BBOX, GPKG

def run():
    cli = MapillaryClient(MAP_TOKEN)
    seq_pts = defaultdict(list)     # seq_id -> [(lon, lat, ts), ...]
    after = None

    while True:
        params = {
            "fields": "id,geometry,captured_at,sequence",  # 'sequence' simple
            "bbox": BBOX,
            "limit": 500,  # ↓ réduire un peu la charge
        }
        if after:
            params["after"] = after

        js = cli.get("images", params)
        data = js.get("data", [])

        for it in data:
            # accepter 'sequence' string OU objet {'id': ...}
            seq_raw = it.get("sequence")
            if isinstance(seq_raw, dict):
                seq_id = seq_raw.get("id")
            else:
                seq_id = seq_raw

            geom = (it.get("geometry") or {}).get("coordinates")
            t = it.get("captured_at")
            if seq_id and geom:
                ts = None
                if t:
                    try:
                        ts = datetime.fromisoformat(t.replace("Z", "+00:00"))
                    except Exception:
                        pass
                # on empile avec timestamp pour trier ensuite
                seq_pts[seq_id].append((geom[0], geom[1], ts))

        after = (js.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break

    # construire les lignes triées par time
    rows = []
    for s, pts in seq_pts.items():
        if len(pts) >= 2:
            pts_sorted = sorted(pts, key=lambda p: (p[2] is None, p[2]))  # None à la fin
            coords = [(x, y) for x, y, _ in pts_sorted]
            capt_times = [p[2] for p in pts_sorted if p[2] is not None]
            rows.append({
                "sequence_id": s,
                "capt_first": min(capt_times) if capt_times else None,
                "capt_last":  max(capt_times) if capt_times else None,
                "geometry": LineString(coords),
            })

    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    save_layer(gdf, GPKG, "mly_sequences")
    print(f"[mly_sequences] {len(gdf)} séquences")

if __name__ == "__main__":
    run()
