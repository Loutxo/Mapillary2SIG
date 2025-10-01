# mapillary2SIG (MVP local/QGIS)

## Objectif
Mettre en place, en local (QGIS + GeoPackage), une **veille continue de l’espace public** à partir des données Mapillary, avec une structure prête à être branchée plus tard sur ArcGIS / PostGIS.  
Trois livrables cibles (progressifs) :

1) **Inventaire semi-automatisé des actifs visibles**  
   (signalisation verticale/horizontale, mobilier urbain, éléments de propreté, végétation, etc.)

2) **Tableau de bord “fraîcheur & couverture”**  
   pour déclencher des **tournées de recensement Mapillary** (zones non couvertes, partiellement couvertes ou images trop anciennes).

3) **Détection d’anomalies thématiques**  
   - **Signalisation** : marquages à refaire (effacés), panneaux absents/dégradés  
   - **Voirie** : affaissements, fissures, **nids-de-poule**  
   - **Propreté** : dépôts sauvages, détritus, végétation sur trottoir (orienter les tournées de balayeurs)  
   - **Service Vert** : pieds d’arbres non entretenus, végétation débordante, état des arbres visibles  
   - **Mobilier urbain** : éléments endommagés / disparus

Le **MVP** inclus :
- Extraction **Mapillary** (images, séquences, détections) via API Graph,
- Stockage **local** dans un **GeoPackage unique** (`data/uc_mapillary.gpkg`),
- Script **audit** calculant pour chaque tronçon : `% de couverture`, **dernière date de photo**, **statut** (`OK / PARTIEL / MANQUANT`).

---

## Démarrage rapide
1. Créez un token Mapillary (Graph API) et placez-le dans `.env` (copie de `.env.example`).
2. Installez les dépendances (voir `pyproject.toml`) dans un venv.
3. Exportez la voirie d'Uccle depuis OSM (QuickOSM) en GeoPackage ou GeoJSON, placez le fichier dans `data/input/voirie_uc.gpkg` (ou `.geojson`).
4. Exécutez:
   ```bash
   make fetch-seq fetch-img audit
   ```
5. Ouvrez `data/uc_mapillary.gpkg` dans QGIS (couches `voirie_uc`, `mly_sequences`, `mly_images`, `audit_rues`).

> MVP = stockage GeoPackage local. La structure anticipe une migration PostGIS/ArcGIS.


---

## Prérequis
- **Python 3.10+**
- QGIS (recommandé pour la visualisation)
- Un **token Mapillary** (Graph API)

---

## Installation (environnement Python)
```bash
# 1) créer et activer un venv (exemple Windows PowerShell)
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
# ou Linux/MacOS
# python -m venv .venv
# source .venv/bin/activate

# 2) installer les dépendances
pip install --upgrade pip
pip install .
# pour l’install dev (editable) + extras éventuels:
pip install -e ".[dev]"

# 3) copier la config
cp .env.example .env
# puis éditer .env et renseigner MAPILLARY_TOKEN (et la BBOX si besoin)

