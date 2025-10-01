import os
from dotenv import load_dotenv

load_dotenv()

GPKG = os.getenv("GPKG_PATH", "data/uc_mapillary.gpkg")
MAP_TOKEN = os.getenv("MAPILLARY_TOKEN")
BBOX = os.getenv("COMMUNE_BBOX", "4.30,50.77,4.41,50.82")  # Uccle approx
