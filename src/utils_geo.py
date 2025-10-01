import geopandas as gpd
from pathlib import Path

def ensure_gpkg(path: str):
    Path(path).parent.mkdir(parents=True, exist_ok=True)

def save_layer(gdf, gpkg_path, layer):
    gpkg_path = Path(gpkg_path)
    gpkg_path.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(gpkg_path, layer=layer, driver="GPKG")
