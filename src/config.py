import os
from pathlib import Path
from dotenv import load_dotenv, find_dotenv
load_dotenv(find_dotenv(usecwd=True), override=False)   



MAP_TOKEN = os.getenv("MAPILLARY_TOKEN")
BBOX = os.getenv("COMMUNE_BBOX", "4.30,50.77,4.41,50.82")  # Uccle approx

# Racine du projet = dossier Mapillary2SIG
PROJ_ROOT = Path(__file__).resolve().parents[2]

# Permettre un override par variable d'env: M2SIG_GPKG
GPKG = PROJ_ROOT / "Mapillary2SIG" / "data" / "uc_mapillary.gpkg"
# GPKG = os.getenv("GPKG_PATH", "data/uc_mapillary.gpkg")

# (optionnel) dossier voirie
VOIRIE_GPKG = PROJ_ROOT / "Mapillary2SIG" / "data" / "input" / "voirie_uc.gpkg"
VOIRIE_LAYER = "highway_uc"

