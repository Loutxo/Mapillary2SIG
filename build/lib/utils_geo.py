import geopandas as gpd
from pathlib import Path

def ensure_gpkg(path: str):
    Path(path).parent.mkdir(parents=True, exist_ok=True)

def save_layer(gdf: gpd.GeoDataFrame, gpkg_path: str, layer: str):
    ensure_gpkg(gpkg_path)
    gdf.to_file(gpkg_path, layer=layer, driver="GPKG")
