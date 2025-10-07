# -*- coding: utf-8 -*-
# src/mapillary/fetch_detections_px.py
from __future__ import annotations
import argparse, os, json
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd, geopandas as gpd
from shapely.geometry import box
from shapely.ops import unary_union
try:
    from dotenv import load_dotenv; load_dotenv()
except Exception:
    pass

from .client import MapillaryClient

# ---------- BBOX helpers ----------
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
# Liste "large" par défaut ≈ All points (mobilier) + feux + marquages
DEFAULT_PX_VALUES = [
    "object--traffic-sign","object--traffic-light","object--street-light","object--pole","object--utility-pole",
    "object--bench","object--bollard","object--bike-rack","object--trash-can","object--dumpster",
    "object--waste-container","object--garbage-bag","object--litter","object--barrier--temporary",
    "object--traffic-cone","object--bus-stop","object--mailbox","object--parking-meter","object--phone-booth",
    "object--cctv-camera","object--manhole","object--catch-basin","object--drain","object--fire-hydrant",
    "object--junction-box","object--sign--advertisement","object--sign--information","object--sign--store",
    "object--water-valve","object--road-marking","object--crosswalk-plain"
]
def _px_values_from_env() -> List[str]:
    raw = (os.getenv("M2SIG_OBJECT_VALUES","") or "").strip().lower()
    if not raw or raw in ("all","*","default"):
        return DEFAULT_PX_VALUES
    return [t for t in (s.strip() for s in raw.split(",")) if t]

def _fetch_image_detections(cli: MapillaryClient, image_id: str, obj_values: List[str], page_limit: int) -> List[Dict[str,Any]]:
    # Edge canonique: "/{id}/detections"
    params = {
        "fields": "id,value,geometry,created_at",
        "object_values": ",".join(obj_values),
        "limit": str(page_limit),
    }
    out: List[Dict[str,Any]] = []
    try:
        for page in cli.paginate(f"{image_id}/detections", params):
            out.extend(page if isinstance(page, list) else page.get("data", []))
    except Exception as e:
        print(f"[warn] {image_id}/detections -> {e}")
    return out

# ---------- main ----------
def run():
    ap=argparse.ArgumentParser(description="Détections 'pixels' → ancrées au point image; clip final BBOX/masque.")
    ap.add_argument("--out", required=True, help="GeoPackage de sortie")
    ap.add_argument("--layer", default="mly_detections_px", help="Nom de couche de sortie")
    ap.add_argument("--source-layer", default="mly_images", help="Couche d’images source (id/image_id, géométrie point)")
    ap.add_argument("--bbox", help='"minx,miny,maxx,maxy" (sinon ENV BBOX/COMMUNE_BBOX ou bounds de la couche images)')
    ap.add_argument("--workers", type=int, default=int(os.getenv("M2SIG_WORKERS","6")))
    ap.add_argument("--page-limit", type=int, default=int(os.getenv("M2SIG_PX_PAGE_LIMIT","1000")), help="Taille de page API")
    ap.add_argument("--mask-layer", help="Couche du GPKG --out à utiliser comme masque (ex: commune_uc)")
    ap.add_argument("--mask-buffer", type=float, default=0.0, help="Buffer (m) si le masque n'est pas polygonal")
    ap.add_argument("--clip-bbox", action="store_true", default=True)
    args=ap.parse_args()

    bbox=_resolve_bbox(args.bbox, args.out, args.source_layer)
    minx,miny,maxx,maxy=bbox
    print(f"[mly_detections_px] BBOX: {bbox}")

    imgs=gpd.read_file(args.out, layer=args.source_layer)
    if imgs.empty:
        print(f"[mly_detections_px] couche source vide: {args.source_layer}")
        gpd.GeoDataFrame(geometry=[], crs="EPSG:4326").to_file(args.out, layer=args.layer, driver="GPKG")
        return

    bbox_poly=box(minx,miny,maxx,maxy)
    mask_geom = _load_mask_polygon(args.out, args.mask_layer, args.mask_buffer) if args.mask_layer else None

    # Sous-ensemble d’images dans la BBOX (on reclippera au masque à la fin)
    imgs=imgs[imgs.geometry.within(bbox_poly)].copy()
    id_col = "id" if "id" in imgs.columns else ("image_id" if "image_id" in imgs.columns else None)
    if id_col is None: raise RuntimeError("La couche images ne contient pas 'id' ni 'image_id'.")
    imgs["image_id"]=imgs[id_col].astype(str)
    imgs=imgs[["image_id","geometry"]].drop_duplicates()
    print(f"[mly_detections_px] images à traiter: {len(imgs)} (source={args.source_layer}, workers={args.workers})")

    cli=MapillaryClient()
    px_values = _px_values_from_env()
    print(f"[mly_detections_px] object_values: {len(px_values)} classes")

    # Collecte parallèle
    records: List[Dict[str,Any]]=[]
    def _worker(row):
        dets=_fetch_image_detections(cli, row.image_id, px_values, args.page_limit)
        out=[]
        for d in dets:
            out.append({
                "image_id": row.image_id,
                "value": d.get("value"),
                "object_value": d.get("value"),              # clé pour ta symbologie QGIS
                "px_geometry_raw": json.dumps(d.get("geometry", {}), ensure_ascii=False),
                "created_at": d.get("created_at")})
        return out

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        fut=[ex.submit(_worker, r) for r in imgs.itertuples(index=False)]
        for f in as_completed(fut):
            records.extend(f.result())

    if not records:
        gpd.GeoDataFrame(geometry=[], crs="EPSG:4326").to_file(args.out, layer=args.layer, driver="GPKG")
        print("[mly_detections_px] 0 détection"); return

    df=pd.DataFrame.from_records(records)
    gdf=df.merge(imgs, on="image_id", how="left")
    gdf=gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")

    # Clip final
    before=len(gdf)
    if mask_geom is not None:
        gdf=gdf[gdf.geometry.within(mask_geom)]
        print(f"[mly_detections_px] clip masque '{args.mask_layer}': {before} → {len(gdf)}")
    elif args.clip_bbox:
        gdf=gdf[gdf.geometry.within(bbox_poly)]
        print(f"[mly_detections_px] clip BBOX: {before} → {len(gdf)}")

    gdf.to_file(args.out, layer=args.layer, driver="GPKG")
    print(f"[mly_detections_px] {len(gdf)} détections (pixels) → {args.out}::{args.layer}")

if __name__=="__main__":
    run()
