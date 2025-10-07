# -*- coding: utf-8 -*-
# src/mapillary/fetch_mapfeatures.py
from __future__ import annotations
import os, argparse, math
from typing import List, Dict, Any, Tuple, Optional

import geopandas as gpd
import pandas as pd
from shapely.geometry import box, shape
from shapely.ops import unary_union

try:
    from dotenv import load_dotenv; load_dotenv()
except Exception:
    pass

from .client import MapillaryClient

# ---------------- BBOX helpers ----------------
def _parse_bbox(b: str) -> Tuple[float,float,float,float]:
    p=[t.strip() for t in b.strip().replace("[","").replace("]","").split(",") if t.strip()]
    if len(p)!=4: raise RuntimeError(f"BBOX invalide: {b!r}")
    x1,y1,x2,y2=map(float,p)
    if x1>=x2 or y1>=y2: raise RuntimeError(f"BBOX invalide (min>=max): {b!r}")
    return (x1,y1,x2,y2)

def _bbox_from_env() -> Optional[Tuple[float,float,float,float]]:
    raw=(os.getenv("BBOX","") or "").strip()
    return _parse_bbox(raw) if raw else None

def _resolve_bbox(arg_bbox: Optional[str]) -> Tuple[float,float,float,float]:
    if arg_bbox: return _parse_bbox(arg_bbox)
    b=_bbox_from_env()
    if b: return b
    raise RuntimeError("BBOX manquant (option --bbox ou variable d'env BBOX).")

# ---------------- mask helper ----------------
def _load_mask_polygon(gpkg_path: str, layer_name: str, buffer_m: float = 0.0):
    """
    Charge une couche (quelque soit son CRS) et renvoie un polygone masque en EPSG:4326.
    Si non-polygone, buffer (m) en EPSG:3857 avant union.
    """
    g = gpd.read_file(gpkg_path, layer=layer_name)
    if g.empty:
        raise RuntimeError(f"Masque vide: {layer_name}")

    # Harmonise CRS → 4326 (détecte heuristiquement si coordonnées 'mètres')
    if g.crs is None:
        minx, miny, maxx, maxy = g.total_bounds
        guess = 4326
        if max(abs(minx), abs(maxx)) > 180 or max(abs(miny), abs(maxy)) > 90:
            guess = 3857
        print(f"[mapfeatures] [mask] CRS manquant → on suppose EPSG:{guess}")
        g = g.set_crs(guess)

    if g.crs.to_epsg() != 4326:
        print(f"[mapfeatures] [mask] reprojection {g.crs.to_string()} → EPSG:4326")
        g = g.to_crs(4326)

    if g.geom_type.isin(["Polygon","MultiPolygon"]).any():
        geom = unary_union(g.geometry)
    else:
        g3857 = g.to_crs(3857)
        geom = unary_union(g3857.buffer(buffer_m).geometry).to_crs(4326)
    return geom

# ---------------- tiling ----------------
MAX_AREA = 0.0095  # deg², limite API Mapillary (officielle ≈ 0.01)
def _tiles_for_bbox(bbx: Tuple[float,float,float,float]) -> List[Tuple[float,float,float,float]]:
    minx,miny,maxx,maxy = bbx
    area = (maxx-minx)*(maxy-miny)
    if area <= MAX_AREA: return [bbx]
    # découpe en colonnes égales
    ncols = math.ceil(area / MAX_AREA)
    dx = (maxx - minx) / ncols
    tiles=[]
    for i in range(ncols):
        x1 = minx + i*dx
        x2 = minx + (i+1)*dx
        tiles.append((x1,miny,x2,maxy))
    print(f"[mapfeatures] BBOX: {bbx} (aire {area:.6f} deg²) → {len(tiles)} tuile(s)")
    return tiles

# ---------------- object_value filter ----------------
def _object_values_from_env() -> Optional[List[str]]:
    raw=(os.getenv("M2SIG_OBJECT_VALUES","") or "").strip().lower()
    if not raw or raw in ("all","*"):
        return None  # pas de filtre → "all"
    return [t for t in (s.strip() for s in raw.split(",")) if t]

# ---------------- API fetch ----------------
FIELDS = "id,geometry,object_value,first_seen_at,last_seen_at"
DEFAULT_LAYERS = ["point","traffic_sign"]  # comme l'UI Mapillary

def _fetch_tile(cli: MapillaryClient,
                bb: Tuple[float,float,float,float],
                layers: List[str],
                object_values: Optional[List[str]],
                page_limit: int = 500) -> List[Dict[str,Any]]:
    minx,miny,maxx,maxy=bb
    params = {
        "fields": FIELDS,
        "bbox": f"{minx},{miny},{maxx},{maxy}",
        "layers": ",".join(layers),
        "limit": str(page_limit),
    }
    if object_values:
        params["object_values"] = ",".join(object_values)

    data: List[Dict[str,Any]]=[]
    after=None
    while True:
        if after: params["after"]=after
        js = cli.get("map_features", params)
        batch = js.get("data",[])
        data.extend(batch)
        after = js.get("paging",{}).get("cursors",{}).get("after")
        if not after: break
    return data

# ---------------- normalize ----------------
def _normalize_records(recs: List[Dict[str,Any]]) -> gpd.GeoDataFrame:
    rows=[]
    for it in recs:
        try:
            geom = shape(it.get("geometry"))
        except Exception:
            continue
        rows.append({
            "id": it.get("id"),
            "object_value": it.get("object_value"),
            "first_seen_at": it.get("first_seen_at"),
            "last_seen_at": it.get("last_seen_at"),
            "geometry": geom
        })
    if not rows:
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    return gdf

# ---------------- main ----------------
def run():
    ap = argparse.ArgumentParser(description="Mapillary map_features → GPKG (tuile auto, filtre object_value, split points/signs, masque optionnel)")
    ap.add_argument("--out", required=True, help="GeoPackage de sortie")
    ap.add_argument("--layer", default="mly_mapfeatures", help="Couche unifiée de sortie")
    ap.add_argument("--bbox", help='"minx,miny,maxx,maxy" (sinon ENV BBOX)')
    ap.add_argument("--layers", default="point,traffic_sign", help="Couches API (point,traffic_sign)")
    ap.add_argument("--points-layer", help="Écrire un sous-ensemble 'object--*' ici (ex: mly_points)")
    ap.add_argument("--signs-layer", help="Écrire un sous-ensemble trafic ici (ex: mly_traffic_signs)")
    ap.add_argument("--page-limit", type=int, default=int(os.getenv("M2SIG_MF_PAGE_LIMIT","500")))
    # masque optionnel
    ap.add_argument("--mask-layer", help="Couche masque dans le GPKG --out (ex: commune_uc)")
    ap.add_argument("--mask-buffer", type=float, default=0.0, help="Buffer (m) si le masque n'est pas polygonal")
    ap.add_argument("--no-bbox-clip", action="store_true", help="Ne pas appliquer de clip BBOX final (par défaut on clippe)")
    args = ap.parse_args()

    bbox = _resolve_bbox(args.bbox)
    tiles = _tiles_for_bbox(bbox)
    layers = [s.strip() for s in args.layers.split(",") if s.strip()]
    obj_vals = _object_values_from_env()
    print(f"[mapfeatures] Couches API: {','.join(layers)}")
    print(f"[mapfeatures] Filtre object_value: {'all' if not obj_vals else obj_vals}")

    cli = MapillaryClient()

    all_feats: List[Dict[str,Any]]=[]
    for bb in tiles:
        feats = _fetch_tile(cli, bb, layers, obj_vals, args.page_limit)
        print(f"[mapfeatures] tuile {bb} → {len(feats)} objets bruts")
        all_feats.extend(feats)

    gdf = _normalize_records(all_feats)
    if gdf.empty:
        gdf.to_file(args.out, layer=args.layer, driver="GPKG")
        print(f"[mapfeatures] 0 objet → {args.out}::{args.layer}")
        return

    # clip final BBOX (sécurité)
    if not args.no_bbox_clip:
        minx,miny,maxx,maxy=bbox
        bbpoly = box(minx,miny,maxx,maxy)
        before=len(gdf)
        gdf = gdf[gdf.geometry.intersects(bbpoly)]
        print(f"[mapfeatures] clip BBOX → {before} → {len(gdf)}")

    # clip masque optionnel
    if args.mask_layer:
        mask_geom = _load_mask_polygon(args.out, args.mask_layer, args.mask_buffer)
        before=len(gdf)
        gdf = gdf[gdf.geometry.intersects(mask_geom)]
        print(f"[mapfeatures] clip masque '{args.mask_layer}' → {before} → {len(gdf)}")

    # écriture couche unifiée
    gdf.to_file(args.out, layer=args.layer, driver="GPKG")
    print(f"[mapfeatures] écrit {len(gdf)} objets → {args.out}::{args.layer}")

    # sous-couches (comme l’UI Mapillary : points vs panneaux)
    if args.points_layer:
        pts = gdf[gdf["object_value"].fillna("").str.startswith("object--")]
        pts.to_file(args.out, layer=args.points_layer, driver="GPKG")
        print(f"[mapfeatures] points: {len(pts)} → {args.out}::{args.points_layer}")

    if args.signs_layer:
        signs = gdf[~gdf["object_value"].fillna("").str.startswith("object--")]
        signs.to_file(args.out, layer=args.signs_layer, driver="GPKG")
        print(f"[mapfeatures] panneaux: {len(signs)} → {args.out}::{args.signs_layer}")

if __name__ == "__main__":
    run()
