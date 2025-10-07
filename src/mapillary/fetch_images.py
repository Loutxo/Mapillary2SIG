# src/mapillary/fetch_images.py
from __future__ import annotations

import os
import argparse
from typing import List, Dict, Any, Optional

import pandas as pd
import geopandas as gpd
from shapely.geometry import Point
from shapely.geometry import box
from shapely.ops import unary_union
from dotenv import load_dotenv, find_dotenv
from src.mapillary.client import MapillaryClient

# ---------------------------
# .env & utils
# ---------------------------

MAX_AREA = 0.0095  # limite API ~0.01 deg²
def _load_mask_polygon(gpkg_path: str, layer_name: str, buffer_m: float = 0.0):
     g = gpd.read_file(gpkg_path, layer=layer_name)
     if g.empty:
         raise RuntimeError(f"Masque vide: {layer_name}")
     # Harmonise en EPSG:4326
     if g.crs is None:
         g = g.set_crs(4326)
     elif g.crs.to_epsg() != 4326:
         g = g.to_crs(4326)
     # Polygon/MultiPolygon → union ; sinon buffer en m
     if g.geom_type.isin(["Polygon","MultiPolygon"]).any():
         return unary_union(g.geometry)
     g3857 = g.to_crs(3857)
     geom_3857 = unary_union(g3857.buffer(buffer_m).geometry)
     return gpd.GeoSeries([geom_3857], crs=3857).to_crs(4326).iloc[0]

def _tiles_for_bbox(bbx):
     minx,miny,maxx,maxy = bbx
     area = (maxx-minx)*(maxy-miny)
     if area <= MAX_AREA:
         return [bbx]
     # découpe en colonnes
     import math
     ncols = math.ceil(area / MAX_AREA)
     dx = (maxx - minx) / ncols
     return [(minx+i*dx, miny, minx+(i+1)*dx, maxy) for i in range(ncols)]

def _tiles_for_mask(mask_geom):
     tiles = _tiles_for_bbox(mask_geom.bounds)
     return [t for t in tiles if box(*t).intersects(mask_geom)]

def _load_env() -> None:
    dotenv_path = find_dotenv(usecwd=True)
    print(f"[env] .env: {dotenv_path or '(non trouvé)'}")
    load_dotenv(dotenv_path=dotenv_path or None, override=False)


def _parse_bbox(b: Optional[str]) -> Optional[List[float]]:
    if not b:
        return None
    parts = [p.strip() for p in b.split(",")]
    if len(parts) != 4:
        return None
    try:
        return [float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3])]
    except Exception:
        return None


def _bbox() -> List[float]:
    raw = os.getenv("BBOX") or os.getenv("COMMUNE_BBOX")
    bb = _parse_bbox(raw)
    if not bb:
        print(f"[env] BBOX raw={os.getenv('BBOX')!r}, COMMUNE_BBOX raw={os.getenv('COMMUNE_BBOX')!r}")
        raise SystemExit("BBOX non défini dans l'environnement (.env) — format minx,miny,maxx,maxy")
    return bb


def _recent_window() -> tuple[pd.Timestamp, pd.Timestamp]:
    days = int(os.getenv("M2SIG_RECENT_DAYS", "3650"))
    end = pd.Timestamp.utcnow()
    start = end - pd.Timedelta(days=days)
    return (start, end)

def _parse_ts(val):
    """Convertit un champ date Mapillary en Timestamp UTC (devine s/ms/us ou ISO)."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return pd.NaT
    try:
        # numérique -> deviner l'unité
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            v = int(val)
            # bornes grossières : s ~ 1e9, ms ~ 1e12, us ~ 1e15
            if v >= 1_000_000_000_000_000:  # >= 1e15 → microsecondes
                return pd.to_datetime(v, unit="us", utc=True, errors="coerce")
            elif v >= 1_000_000_000_000:    # >= 1e12 → millisecondes
                return pd.to_datetime(v, unit="ms", utc=True, errors="coerce")
            else:                           # sinon → secondes
                return pd.to_datetime(v, unit="s", utc=True, errors="coerce")
        # chaîne ISO 8601
        return pd.to_datetime(str(val), utc=True, errors="coerce")
    except Exception:
        return pd.NaT

# ---------------------------
# Normalisation item image
# ---------------------------

def _ensure_fields(it: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Normalise un item 'image' de l'API :
    - 'sequence' peut être un dict {'id': ...} ou directement un str '...'
    - 'computed_geometry' prioritaire, sinon 'geometry'
    - 'captured_at' parsé en UTC ; si absent → NaT
    Retourne None si pas de coordonnées valides.
    """
    # Séquence → seq_id
    seq = it.get("sequence", None)
    if isinstance(seq, dict):
        seq_id = seq.get("id")
    elif isinstance(seq, str):
        seq_id = seq
    else:
        seq_id = None

    # Géométrie
    coords = None
    if isinstance(it.get("computed_geometry"), dict):
        coords = it["computed_geometry"].get("coordinates")
    if coords is None and isinstance(it.get("geometry"), dict):
        coords = it["geometry"].get("coordinates")
    if not (isinstance(coords, (list, tuple)) and len(coords) >= 2):
        return None

    ts_raw = _parse_ts(
    it.get("captured_at")
    or it.get("computed_captured_at")
    or it.get("exif_timestamp")
    )
    ts = pd.to_datetime(ts_raw, utc=True, errors="coerce") if ts_raw else pd.NaT

    return {
        "image_id": it.get("id"),
        "sequence_id": seq_id,
        "captured_at": ts,
        "geometry": Point(float(coords[0]), float(coords[1])),
    }


def _dedup_by_distance(gdf: gpd.GeoDataFrame, meters: float) -> gpd.GeoDataFrame:
    """
    Déduplication simple: 1 image par cellule ~meters en EPSG:3857 (approx. m).
    Si 'captured_at' existe, on préfère la plus récente.
    """
    if gdf.empty:
        return gdf
    w = gdf.to_crs(3857)
    step = max(1.0, float(meters))
    w["_cell"] = (w.geometry.x // step).astype("int64").astype(str) + "_" + (w.geometry.y // step).astype("int64").astype(str)
    if "captured_at" in w.columns:
        w = w.sort_values("captured_at", ascending=False)
    w = w.drop_duplicates(subset=["_cell"])
    return w.drop(columns=["_cell"]).to_crs(4326)

def split_bbox(bbox, max_area=0.0095):
    """Découpe bbox (minx, miny, maxx, maxy) en sous-bbox <= max_area (deg²)."""
    minx, miny, maxx, maxy = [float(x) for x in bbox]
    def area(bb): return (bb[2]-bb[0]) * (bb[3]-bb[1])
    stack = [(minx, miny, maxx, maxy)]
    out = []
    while stack:
        bb = stack.pop()
        if area(bb) <= max_area:
            out.append(bb); continue
        x1,y1,x2,y2 = bb
        w, h = (x2-x1), (y2-y1)
        if w >= h:
            xm = x1 + w/2
            stack += [(x1,y1,xm,y2), (xm,y1,x2,y2)]
        else:
            ym = y1 + h/2
            stack += [(x1,y1,x2,ym), (x1,ym,x2,y2)]
    return out

# ---------------------------
# Fetch
# ---------------------------

def fetch_images_bbox(cli: MapillaryClient, bbox: List[float], page_limit: int = 1000) -> List[Dict[str, Any]]:
    """
    Télécharge toutes les images intersectant la BBOX via Graph API (pagination incluse).
    """
    fields = "id,sequence,computed_geometry,geometry,captured_at,computed_captured_at,exif_timestamp"
    params = {
        "bbox": ",".join(str(x) for x in bbox),
        "fields": fields,
        "limit": int(page_limit),
    }

    total_raw = 0
    total_norm = 0
    pages = 0
    items: List[Dict[str, Any]] = []

    for page in cli.paginate("images", params):
        pages += 1
        total_raw += len(page)
        for it in page:
            norm = _ensure_fields(it)
            if norm:
                items.append(norm)
                total_norm += 1

    print(f"[api] pages={pages}, items bruts={total_raw}, normalisés={total_norm}")
    return items


def _save_gpkg(gdf: gpd.GeoDataFrame, out_path: str, layer: str) -> None:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    gdf.to_file(out_path, layer=layer, driver="GPKG")


def run() -> None:
    _load_env()

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--layer", required=True)
    ap.add_argument("--dedup_meters", type=float, default=25.0,
                    help="Pas de déduplication spatiale (~m). Utilisé si SAVE_ALL=False.")
    ap.add_argument("--mask-layer", help="Couche masque dans le GPKG --out (ex: commune_uc)")
    ap.add_argument("--mask-buffer", type=float, default=0.0, help="Buffer (m) si le masque n'est pas polygonal")
    ap.add_argument("--page-limit", type=int, default=int(os.getenv("M2SIG_IMG_PAGE_LIMIT","1000")))
    args = ap.parse_args()

    token = (os.getenv("MAPILLARY_TOKEN") or "").strip()
    if not token:
        raise SystemExit("MAPILLARY_TOKEN manquant dans .env")

    cli = MapillaryClient(
        token=token,
        base_url="https://graph.mapillary.com",
        max_retries=int(os.getenv("HTTP_MAX_RETRIES", "5")),
        timeout=int(os.getenv("HTTP_TIMEOUT_S", "30")),
    )

    start, end = _recent_window()
    save_all = (os.getenv("M2SIG_SAVE_ALL", "1").strip().lower() in {"1", "true", "yes"})
    layer_all = f"{args.layer}_all_recent"

    # -----------------------
    # 1) Déterminer les tuiles à requêter
    # -----------------------
    mask_geom = None
    tiles = None

    if args.mask_layer:
        # collecte guidée par le polygone (pas besoin de BBOX)
        mask_geom = _load_mask_polygon(args.out, args.mask_layer, args.mask_buffer)
        tiles = _tiles_for_mask(mask_geom)
        print(f"[mly_images] collecte par masque '{args.mask_layer}': {len(tiles)} tuile(s)")
    else:
        # fallback BBOX (ENV obligatoire)
        bbox = _bbox()
        print(f"[env] BBOX={bbox}")
        tiles = split_bbox(bbox)
        print(f"[mly_images] collecte par BBOX: {len(tiles)} tuile(s)")

    # -----------------------
    # 2) Téléchargement depuis l'API (tuiles)
    # -----------------------
    items: List[Dict[str, Any]] = []
    for bb in tiles:
        items.extend(fetch_images_bbox(cli, list(bb), page_limit=args.page_limit))

    # -----------------------
    # 3) Conversion → GeoDataFrame
    # -----------------------
    if items:
        gdf = gpd.GeoDataFrame(items, geometry="geometry", crs="EPSG:4326")
    else:
        print("[mly_images] 0 image trouvée par l'API sur ces tuiles.")
        gdf = gpd.GeoDataFrame(
            {"image_id": pd.Series(dtype="object"),
             "sequence_id": pd.Series(dtype="object"),
             "captured_at": pd.Series(dtype="datetime64[ns, UTC]")},
            geometry=gpd.GeoSeries(dtype="geometry"),
            crs="EPSG:4326",
        )

    # 3.b) Clip au masque (si fourni) pour avoir 100% Uccle only
    if mask_geom is not None and not gdf.empty:
        before = len(gdf)
        gdf = gdf[gdf.geometry.intersects(mask_geom)]
        print(f"[mly_images] clip masque '{args.mask_layer}': {before} → {len(gdf)}")

    # -----------------------
    # 4) Sauvegarde “all_recent”
    # -----------------------
    _save_gpkg(gdf, args.out, layer_all)

    # -----------------------
    # 5) Sélection finale (toutes ou dédupliquées) + sauvegarde
    # -----------------------
    if save_all:
        selected = gdf
        print(f"[mly_images] {len(selected)} images (toutes), fenêtre={start.isoformat()}→{end.isoformat()}, SAVE_ALL=True")
    else:
        selected = _dedup_by_distance(gdf, args.dedup_meters)
        print(f"[mly_images] {len(selected)} images (≈1 par ~{int(args.dedup_meters)} m), fenêtre={start.isoformat()}→{end.isoformat()}, SAVE_ALL=False")

    _save_gpkg(selected, args.out, args.layer)

if __name__ == "__main__":
    run()
