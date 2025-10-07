# src/mapillary/fetch_sequences.py
from __future__ import annotations

import argparse
import os
from typing import List, Dict, Any

import pandas as pd
import geopandas as gpd
from shapely.geometry import LineString
from tqdm import tqdm


def _save_gpkg(gdf: gpd.GeoDataFrame, out_path: str, layer: str) -> None:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    gdf.to_file(out_path, layer=layer, driver="GPKG")


def _load_images(out_path: str, images_layer: str) -> gpd.GeoDataFrame:
    try:
        gdf = gpd.read_file(out_path, layer=images_layer)
    except Exception as e:
        raise SystemExit(f"Impossible de lire {out_path}::{images_layer} → {e}")
    # Colonnes minimales attendues
    for col in ("image_id", "sequence_id", "geometry"):
        if col not in gdf.columns:
            raise SystemExit(f"Layer {images_layer}: colonne manquante '{col}'")
    # Horodatage optionnel
    if "captured_at" not in gdf.columns:
        gdf["captured_at"] = pd.NaT
    return gdf


def _build_sequences_from_images(imgs: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    # On garde les points avec un sequence_id défini
    pts = imgs.dropna(subset=["sequence_id"]).copy()
    if pts.empty:
        return gpd.GeoDataFrame(
            {"sequence_id": pd.Series(dtype="object"),
             "n_images": pd.Series(dtype="int64"),
             "start_ts": pd.Series(dtype="datetime64[ns, UTC]"),
             "end_ts": pd.Series(dtype="datetime64[ns, UTC]"),
             "length_m": pd.Series(dtype="float")},
            geometry=gpd.GeoSeries(dtype="geometry"),
            crs="EPSG:4326",
        )

    rows: List[Dict[str, Any]] = []
    # Progression
    groups = list(pts.groupby("sequence_id", sort=False))
    for seq_id, df in tqdm(groups, desc="[mly_sequences] construction", unit="seq"):
        # Tri temporel si possible, sinon sur l'ID image
        if df["captured_at"].notna().any():
            df = df.sort_values(["captured_at", "image_id"])
        else:
            df = df.sort_values("image_id")

        coords = [geom.coords[0] for geom in df.geometry.values if geom and not geom.is_empty]
        if len(coords) < 2:
            continue

        line = LineString(coords)
        # Longueur en mètres
        length_m = (
            gpd.GeoSeries([line], crs="EPSG:4326")
            .to_crs(3857)
            .length.iloc[0]
        )

        rows.append(
            {
                "sequence_id": seq_id,
                "n_images": int(len(coords)),
                "start_ts": df["captured_at"].min(),
                "end_ts": df["captured_at"].max(),
                "length_m": float(length_m),
                "geometry": line,
            }
        )

    if not rows:
        return gpd.GeoDataFrame(
            {"sequence_id": pd.Series(dtype="object"),
             "n_images": pd.Series(dtype="int64"),
             "start_ts": pd.Series(dtype="datetime64[ns, UTC]"),
             "end_ts": pd.Series(dtype="datetime64[ns, UTC]"),
             "length_m": pd.Series(dtype="float")},
            geometry=gpd.GeoSeries(dtype="geometry"),
            crs="EPSG:4326",
        )

    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def run() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Chemin GeoPackage de sortie")
    ap.add_argument("--layer", required=True, help="Nom de la couche séquences")
    ap.add_argument(
        "--images-layer",
        default="mly_images_all_recent",
        help="Layer d’images source (par défaut: mly_images_all_recent)",
    )
    args = ap.parse_args()

    imgs = _load_images(args.out, args.images_layer)
    if imgs.empty:
        print("[mly_sequences] 0 image → 0 séquence")
        # on écrit tout de même une couche vide
        _save_gpkg(
            gpd.GeoDataFrame(
                {"sequence_id": pd.Series(dtype="object"),
                 "n_images": pd.Series(dtype="int64"),
                 "start_ts": pd.Series(dtype="datetime64[ns, UTC]"),
                 "end_ts": pd.Series(dtype="datetime64[ns, UTC]"),
                 "length_m": pd.Series(dtype="float")},
                geometry=gpd.GeoSeries(dtype="geometry"),
                crs="EPSG:4326",
            ),
            args.out, args.layer
        )
        return

    seqs = _build_sequences_from_images(imgs)
    print(f"[mly_sequences] {len(seqs)} séquences (reconstruites depuis {len(imgs)} images)")

    _save_gpkg(seqs, args.out, args.layer)


if __name__ == "__main__":
    run()
