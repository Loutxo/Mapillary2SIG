import sys
from pathlib import Path
import geopandas as gpd
from src.utils_geo import save_layer
from src.config import GPKG

def main():
    if len(sys.argv) < 2:
        print("Usage: python -m src.ingestion.load_voirie <chemin-fichier-voirie.(gpkg|geojson|shp)>")
        sys.exit(1)
    in_path = Path(sys.argv[1])
    if not in_path.exists():
        print(f"Introuvable: {in_path}")
        sys.exit(2)
    gdf = gpd.read_file(in_path)
    # Normalisation minimale
    if "nom" not in gdf.columns:
        # Essayer des champs OSM courants
        for c in ["name","NAME","street","highway"]:
            if c in gdf.columns:
                gdf = gdf.rename(columns={c:"nom"})
                break
    if "id_rue" not in gdf.columns:
        gdf["id_rue"] = gdf.index.astype(str)
    gdf = gdf.to_crs(4326)
    save_layer(gdf[["id_rue","nom","geometry"]], GPKG, "voirie_uc")
    print(f"[voirie_uc] {len(gdf)} tronçons chargés")

if __name__ == "__main__":
    main()
