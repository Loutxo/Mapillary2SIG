import geopandas as gpd
from shapely.geometry import LineString
from shapely.ops import unary_union
import pandas as pd

from src.utils_geo import save_layer
from src.config import GPKG

BUFFER_M = 3.0  # m
COVER_OK = 0.8  # 80 %
MONTHS_OK = 24
MONTHS_WARN = 48

def run():
    voirie = gpd.read_file(GPKG, layer="voirie_uc").to_crs(3857)
    seq = gpd.read_file(GPKG, layer="mly_sequences").to_crs(3857)
    imgs = gpd.read_file(GPKG, layer="mly_images")  # dates restent en attributs
    if seq.empty:
        raise SystemExit("Aucune séquence. Lancez fetch_sequences d'abord.")
    if voirie.empty:
        raise SystemExit("Aucune voirie. Chargez la couche via load_voirie d'abord.")

    # Buffer des séquences pour couverture (petit buffer latéral)
    seq_buf = seq.copy()
    seq_buf["geometry"] = seq_buf.buffer(BUFFER_M)

    # Intersections par tronçon
    inter = gpd.overlay(voirie[["id_rue","geometry"]], seq_buf[["geometry"]], how="intersection")
    inter["len_cov"] = inter.geometry.length
    base = voirie[["id_rue","geometry"]].copy()
    base["long_m"] = base.geometry.length

    cov = inter.groupby("id_rue", as_index=False)["len_cov"].sum()
    audit = base.merge(cov, on="id_rue", how="left")
    audit["len_cov"] = audit["len_cov"].fillna(0.0)
    audit["pct_couv"] = (audit["len_cov"] / audit["long_m"]).clip(0,1).fillna(0.0)

    # Fraîcheur: on associe la dernière date des images proches de chaque tronçon (buffer 10 m)
    imgs = imgs.to_crs(3857)
    tron_buf = base.copy()
    tron_buf["geometry"] = tron_buf.buffer(10)
    join = gpd.sjoin(imgs[["captured_at","geometry"]], tron_buf[["id_rue","geometry"]], predicate="within", how="left")
    last = join.dropna(subset=["id_rue"]).groupby("id_rue")["captured_at"].max().reset_index().rename(columns={"captured_at":"derniere_photo"})
    audit = audit.merge(last, on="id_rue", how="left")

    # Statut (approx via pandas: convertir en mois)
    from datetime import datetime
    now = pd.Timestamp.utcnow()
    def age_months(ts):
        if pd.isna(ts):
            return None
        ts = pd.to_datetime(ts, utc=True)
        return (now.to_period("M") - ts.to_period("M")).n

    audit["age_mois"] = audit["derniere_photo"].apply(age_months)

    def statut(row):
        pct = row["pct_couv"]
        age = row["age_mois"]
        if pct == 0 or age is None or age > MONTHS_WARN:
            return "MANQUANT"
        if pct >= COVER_OK and (age is not None and age <= MONTHS_OK):
            return "OK"
        return "PARTIEL"

    audit["statut"] = audit.apply(statut, axis=1)

    audit = gpd.GeoDataFrame(audit, geometry="geometry", crs=3857).to_crs(4326)
    save_layer(audit[["id_rue","long_m","pct_couv","derniere_photo","age_mois","statut","geometry"]], GPKG, "audit_rues")
    print(f"[audit_rues] {len(audit)} tronçons, champs: pct_couv, derniere_photo, age_mois, statut")

if __name__ == "__main__":
    run()
