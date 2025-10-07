# -*- coding: utf-8 -*-
# src/mapillary/fetch_detections.py
from __future__ import annotations
import argparse, os, time, logging, json
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd, geopandas as gpd
from shapely.geometry import box
from shapely.ops import unary_union
try:
    from dotenv import load_dotenv; load_dotenv()
except Exception:
    pass

from .client import MapillaryClient

LOG = logging.getLogger("mly.detections")
LOG.setLevel(logging.INFO)

# ---------- helpers ----------
def _parse_bbox_str(raw: str) -> Tuple[float,float,float,float]:
    p=[t.strip() for t in raw.strip().replace('[','').replace(']','').split(',') if t.strip()]
    if len(p)!=4: raise RuntimeError(f"BBOX invalide: {raw!r}")
    x1,y1,x2,y2=map(float,p)
    if x1>=x2 or y1>=y2: raise RuntimeError(f"BBOX invalide (min>=max): {raw!r}")
    return (x1,y1,x2,y2)

def _bbox_from_env() -> Optional[Tuple[float,float,float,float]]:
    for k in ("BBOX","COMMUNE_BBOX"):
        raw=(os.getenv(k,'') or '').strip()
        if raw:
            try: return _parse_bbox_str(raw)
            except Exception: pass
    return None

def _bbox_from_gpkg(path: str, src_layer: str) -> Optional[Tuple[float,float,float,float]]:
    if not os.path.exists(path): return None
    try:
        g=gpd.read_file(path, layer=src_layer)
        if not g.empty:
            minx,miny,maxx,maxy=g.total_bounds
            dx=(maxx-minx)*0.01 or 1e-6; dy=(maxy-miny)*0.01 or 1e-6
            return (minx-dx,miny-dy,maxx+dx,maxy+dy)
    except Exception:
        return None
    return None

def _resolve_bbox(arg_bbox: Optional[str], out_path: str, src_layer: str) -> Tuple[float,float,float,float]:
    if arg_bbox: return _parse_bbox_str(arg_bbox)
    b=_bbox_from_env()
    if b: return b
    b=_bbox_from_gpkg(out_path, src_layer)
    if b: return b
    raise RuntimeError("Aucune BBOX trouvée (--bbox / ENV / GPKG images).")

def _load_mask_polygon(gpkg_path: str, layer_name: str, buffer_m: float = 0.0):
    """
    Charge une couche (quelque soit son CRS) et renvoie un polygone masque en EPSG:4326.
    - Si non-polygone, on bufferise en mètres (EPSG:3857) avant union.
    - Détection heuristique de CRS "mètres" (3857 / 31370) quand le CRS est manquant ou incohérent.
    """
    g = gpd.read_file(gpkg_path, layer=layer_name)
    if g.empty:
        raise RuntimeError(f"Masque vide: {layer_name}")

    # --- Harmonisation CRS → 4326
    guess_crs = None
    if g.crs is None:
        guess_crs = 4326
        # heuristique si les bornes ressemblent à des mètres
        minx, miny, maxx, maxy = g.total_bounds
        if max(abs(minx), abs(maxx)) > 180 or max(abs(miny), abs(maxy)) > 90:
            # Belgique : Lambert 72 (31370) ou WebMercator (3857)
            guess_crs = 31370 if (100000 < maxx < 400000 and 100000 < maxy < 400000) else 3857
        print(f"[mask] CRS manquant → on suppose EPSG:{guess_crs}")
        g = g.set_crs(guess_crs)

    # si pas en 4326, on reprojette
    if g.crs.to_epsg() != 4326:
        print(f"[mask] reprojection {g.crs.to_string()} → EPSG:4326")
        g = g.to_crs(4326)

    # --- Construction du polygone masque
    if g.geom_type.isin(["Polygon", "MultiPolygon"]).any():
        from shapely.ops import unary_union
        geom = unary_union(g.geometry)
    else:
        # buffer en mètres si non-polygone
        g3857 = g.to_crs(3857)
        from shapely.ops import unary_union
        geom = unary_union(g3857.buffer(buffer_m).geometry).to_crs(4326)

    return geom

# ---------- API ----------
FIELDS_AGG = "id,image_id,geometry,value,class,confidence"
def _fetch_via_aggregated(cli: MapillaryClient, image_id: str, limit: int) -> List[Dict[str,Any]]:
    items, after = [], None
    while True:
        params = {"image_id": image_id, "fields": FIELDS_AGG, "limit": str(limit)}
        if after: params["after"] = after
        page = cli.get("image_detections", params=params)
        items.extend(page.get("data", []))
        after = page.get("paging", {}).get("cursors", {}).get("after")
        if not after: break
    return items

def _fetch_via_edge(cli: MapillaryClient, image_id: str, limit: int) -> List[Dict[str,Any]]:
    items, after = [], None
    while True:
        params = {"fields": "id,value,geometry,created_at", "limit": str(limit)}
        if after: params["after"] = after
        page = cli.get(f"{image_id}/detections", params=params)
        # Harmoniser image_id si besoin
        data = page.get("data", [])
        for it in data:
            if "image_id" not in it:
                it["image_id"] = image_id
        items.extend(data)
        after = page.get("paging", {}).get("cursors", {}).get("after")
        if not after: break
    return items

def _fetch_for_image(cli: MapillaryClient, image_id: str, limit: int = 1000) -> List[Dict[str,Any]]:
    import requests
    try:
        return _fetch_via_aggregated(cli, image_id, limit)
    except requests.HTTPError as e:
        if getattr(e.response, "status_code", None) == 400:
            return _fetch_via_edge(cli, image_id, limit)  # fallback robuste
        raise

# ---------- main ----------
def run():
    ap = argparse.ArgumentParser(description="Détections agrégées (image_detections) → points image")
    ap.add_argument("--out", required=True, help="GeoPackage de sortie")
    ap.add_argument("--layer", default="mly_detections", help="Nom de couche de sortie")
    ap.add_argument("--source-layer", default="mly_images", help="Couche d’images source (id/image_id, géométrie point)")
    ap.add_argument("--bbox", help='"minx,miny,maxx,maxy"')
    ap.add_argument("--workers", type=int, default=int(os.getenv("M2SIG_WORKERS","6")))
    ap.add_argument("--page-limit", type=int, default=int(os.getenv("M2SIG_DET_PAGE_LIMIT","1000")))
    ap.add_argument("--mask-layer", help="Couche du GPKG --out à utiliser comme masque (ex: commune_uc)")
    ap.add_argument("--mask-buffer", type=float, default=0.0, help="Buffer (m) si le masque n'est pas polygonal")
    args = ap.parse_args()

    bbox=_resolve_bbox(args.bbox, args.out, args.source_layer)
    minx,miny,maxx,maxy=bbox
    print(f"[mly_detections] BBOX: {bbox}")

    imgs=gpd.read_file(args.out, layer=args.source_layer)
    if imgs.empty:
        print(f"[mly_detections] couche source vide: {args.source_layer}")
        gpd.GeoDataFrame(geometry=[], crs="EPSG:4326").to_file(args.out, layer=args.layer, driver="GPKG"); return

    bbox_poly=box(minx,miny,maxx,maxy)
    mask_geom = _load_mask_polygon(args.out, args.mask_layer, args.mask_buffer) if args.mask_layer else None

    imgs=imgs[imgs.geometry.within(bbox_poly)].copy()
    id_col = "id" if "id" in imgs.columns else ("image_id" if "image_id" in imgs.columns else None)
    if id_col is None: raise RuntimeError("La couche images ne contient pas 'id' ni 'image_id'.")
    imgs["image_id"]=imgs[id_col].astype(str)
    imgs=imgs[["image_id","geometry"]].drop_duplicates()
    print(f"[mly_detections] images à traiter: {len(imgs)}")

    cli=MapillaryClient()

    # Collecte séquentielle (stable). Tu peux paralléliser si besoin.
    rows: List[Dict[str,Any]]=[]
    for r in imgs.itertuples(index=False):
        try:
            dets = _fetch_for_image(cli, r.image_id, args.page_limit)
            for d in dets:
                rows.append({
                    "image_id": r.image_id,
                    "value": d.get("value"),
                    "object_value": d.get("value"),          # alias commun
                    "cls": d.get("class") or d.get("cls"),
                    "conf": d.get("confidence"),
                    "px_geometry_raw": json.dumps(d.get("geometry", {}), ensure_ascii=False),
                })
        except Exception as e:
            LOG.warning("image %s: %s", r.image_id, e)

    if not rows:
        gpd.GeoDataFrame(geometry=[], crs="EPSG:4326").to_file(args.out, layer=args.layer, driver="GPKG")
        print("[mly_detections] 0 détection"); return

    df=pd.DataFrame.from_records(rows)
    gdf=df.merge(imgs, on="image_id", how="left")
    gdf=gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")

    before=len(gdf)
    if mask_geom is not None:
        gdf=gdf[gdf.geometry.within(mask_geom)]
        print(f"[mly_detections] clip masque '{args.mask_layer}': {before} → {len(gdf)}")
    else:
        gdf=gdf[gdf.geometry.within(bbox_poly)]
        print(f"[mly_detections] clip BBOX: {before} → {len(gdf)}")

    gdf.to_file(args.out, layer=args.layer, driver="GPKG")
    print(f"[mly_detections] {len(gdf)} détections → {args.out}::{args.layer}")

if __name__ == "__main__":
    run()
