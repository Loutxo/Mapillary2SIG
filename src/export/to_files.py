import geopandas as gpd
from src.config import GPKG

def main():
    # rien à faire: toutes les couches sont déjà dans le GeoPackage unique
    print(f"Tout est déjà dans {GPKG}. Ouvrez-le dans QGIS.")

if __name__ == "__main__":
    main()
