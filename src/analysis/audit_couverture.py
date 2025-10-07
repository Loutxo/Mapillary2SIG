# -*- coding: utf-8 -*-
"""
Audit de couverture (images Mapillary ↔ voirie)
- Ne fabrique PAS de grille fallback : exige une couche voirie (par défaut 'voirie_uc')
- Jointure spatiale (buffer en m) pour dater chaque tronçon avec 'last_seen'
- Marque 'recent' selon M2SIG_RECENT_DAYS (env) et écrit:
  * audit_rues (tous les tronçons, avec last_seen, days_since, recent)
  * audit_rues_recent (seulement les récents)
  * zones_a_capturer (les non-récents)
"""

from __future__ import annotations
from pathlib import Path
import os
import math
import warnings

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import Point
import fiona
from dotenv import load_dotenv, find_dotenv


# ---------------------------
# Utilitaires .env + lecture
# ---------------------------

def _load_env() -> None:
    dotenv_path = find_dotenv(usecwd=True)
    print(f"[env] .env: {dotenv_path or '(non trouvé)'}")
    load_dotenv(dotenv_path=dotenv_path or None, override=False)

def _gpkg() -> str:
    return os.getenv("GPKG_PATH", "data/uc_mapillary.gpkg")

def _layers(path: str) -> set[str]:
    try:
        return set(fiona.listlayers(path))
    except Exception:
        return set()

def _read_layer(path: str, layer: str) -> gpd.GeoDataFrame | None:
    if layer not in _layers(path):
        return None
    gdf = gpd.read_file(path, layer=layer)
    return gdf

# ---------------------------------
# Parsing des timestamps « à tout faire »
# ---------------------------------

def _parse_ts(x):
    if x is None:
        return pd.NaT
    # Déjà un Timestamp
    if isinstance(x, pd.Timestamp):
        # assure tz UTC
        if x.tzinfo is None:
            return x.tz_localize("UTC")
        return x.tz_convert("UTC")
    # Numérique: secondes / millisecondes
    if isinstance(x, (int, float)) and not math.isnan(x):
        # heuristique: > 10^12 → ms ; > 10^9 → s
        v = float(x)
        if v > 1e12:
            return pd.to_datetime(v, unit="ms", utc=True)
        if v > 1e9:
            return pd.to_datetime(v, unit="s", utc=True)
        # sinon on tente en ns (rare)
        return pd.to_datetime(v, unit="ns", utc=True, errors="coerce")
    # Chaîne ISO
    try:
        return pd.to_datetime(x, utc=True, errors="coerce")
    except Exception:
        return pd.NaT

def _pick_best_ts(df: pd.DataFrame) -> pd.Series:
    """
    Choisit la meilleure colonne temporelle parmi diverses variantes possibles.
    Renvoie une Series tz-aware (UTC).
    """
    candidates = [
        "captured_at", "captured_at_any", "captured_at_any_ts",
        "first_seen_at", "last_seen_at", "created_at", "datetime",
        "any_ts", "ts"
    ]
    cols = [c for c in candidates if c in df.columns]
    if not cols:
        return pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")
    s = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")
    for c in cols:
        part = df[c].apply(_parse_ts)
        s = s.fillna(part)
    return s

# ---------------------------
# Coeur de l’audit
# ---------------------------

def run() -> None:
    _load_env()
    gpkg = _gpkg()

    # paramètres
    recent_days = int(os.getenv("M2SIG_RECENT_DAYS", "180"))
    radius_m = float(os.getenv("AUDIT_RADIUS_M", "25"))
    images_layers_preference = [
        "mly_images_all_recent",  # si tu l'as sauvegardé
        "mly_images"
    ]
    voirie_layer_candidates = [
        os.getenv("VOIRIE_LAYER", "voirie_uc"),
        "voirie_uc",
        "voirie", "rues", "roads", "audit_rues"  # au cas où
    ]

    # --- Images
    gdf_img = None
    for lyr in images_layers_preference:
        gdf_img = _read_layer(gpkg, lyr)
        if gdf_img is not None and not gdf_img.empty:
            break
    if gdf_img is None or gdf_img.empty:
        raise SystemExit("[audit] Aucune couche d'images trouvée (mly_images[_all_recent]).")

    s_ts = _pick_best_ts(gdf_img).rename("captured_at")
    gdf_img = gdf_img.copy()
    gdf_img["captured_at"] = s_ts
    nn = gdf_img["captured_at"].notna().sum()
    print(f"[audit] images disponibles: {len(gdf_img)}")
    print(f"[audit] any_ts non-nuls: {nn}")
    if nn:
        ex = gdf_img.loc[gdf_img["captured_at"].notna(), "captured_at"].head(3).astype(str).tolist()
        print(f"[audit] échantillon dates: {ex}")

    # Filtre temporel (fenêtre glissante)
    t_now = pd.Timestamp.now(tz="UTC")
    t_cut = t_now - pd.Timedelta(days=recent_days)
    gdf_recent = gdf_img[gdf_img["captured_at"] >= t_cut].copy()
    print(f"[audit] images récentes retenues: {len(gdf_recent)} (fenêtre={recent_days} j)")
    if gdf_recent.empty:
        warnings.warn("[audit] Aucune image récente dans la fenêtre. Les couches 'recent' seront vides.")

    # --- Voirie
    gdf_v = None
    for cand in voirie_layer_candidates:
        cand = cand.strip()
        if not cand:
            continue
        tmp = _read_layer(gpkg, cand)
        if tmp is not None and not tmp.empty:
            gdf_v = tmp
            voirie_layer = cand
            break

    if gdf_v is None or gdf_v.empty:
        raise SystemExit(
            "[audit] Aucune couche voirie trouvée (ex: 'voirie_uc'). "
            "Ajoute cette couche dans le GeoPackage ou donne VOIRIE_LAYER dans .env."
        )

    # Normaliser la géométrie en LineString
    if gdf_v.geom_type.isin(["MultiLineString"]).any():
        gdf_v = gdf_v.explode(index_parts=True, ignore_index=True)
    gdf_v = gdf_v.set_index(gdf_v.index.astype("int64"))

    # --- Jointure spatiale (buffer images ↔ lignes)
    img_m = gdf_recent.to_crs("EPSG:3857")
    v_m = gdf_v.to_crs("EPSG:3857")

    if not img_m.empty:
        buf = img_m.buffer(radius_m)
        gbuf = gpd.GeoDataFrame(img_m[["captured_at"]], geometry=buf, crs=img_m.crs)
        joined = gpd.sjoin(v_m, gbuf, how="left", predicate="intersects")
        # Agrégation par index des tronçons
        idx_levels = list(range(joined.index.nlevels)) if isinstance(joined.index, pd.MultiIndex) else 0
        agg = (
            joined.groupby(level=idx_levels)[["captured_at"]]
                .max()
                .rename(columns={"captured_at": "last_seen"})
        )
        out = v_m.join(agg, how="left")
    else:
        out = v_m.copy()
        out["last_seen"] = pd.NaT

    # Résultats en WGS84 + colonnes utiles
    out = out.to_crs("EPSG:4326")
    out["last_seen"] = out["last_seen"].astype("datetime64[ns, UTC]")
    out["days_since"] = (t_now - out["last_seen"]).dt.days
    out["recent"] = out["last_seen"].notna() & (out["last_seen"] >= t_cut)

    # Sauvegarde
    out_all = out.copy()
    out_recent = out_all[out_all["recent"]].copy()
    out_to_capture = out_all[~out_all["recent"]].copy()

    out_all.to_file(gpkg, layer="audit_rues", driver="GPKG")
    out_recent.to_file(gpkg, layer="audit_rues_recent", driver="GPKG")
    out_to_capture.to_file(gpkg, layer="zones_a_capturer", driver="GPKG")

    print(f"[audit_rues] {len(out_all)} tronçons (≤ {recent_days} jours, rayon={int(radius_m)} m, voirie={voirie_layer})")
    print(f"[zones_a_capturer]  {len(out_to_capture)} tronçons à planifier")


if __name__ == "__main__":
    run()
