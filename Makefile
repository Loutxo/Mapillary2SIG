PY=python

.PHONY: env fetch-seq fetch-img fetch-obj audit clean
@@
## Charger automatiquement .env (MAPILLARY_TOKEN, BBOX, etc.)
ifneq (,$(wildcard .env))
include .env
export $(shell sed -n 's/^\([^#=]\+\)=.*/\1/p' .env)
endif

.PHONY: help
help:
 	@echo "Cibles disponibles :"
 	@echo "  fetch-seq      → récupérer les séquences"
 	@echo "  fetch-img      → récupérer les images"
 	@echo "  fetch-obj      → récupérer les détections/objets (Mapillary)"
	@echo "  fetch          → tout lancer : seq → img → obj"
 	@echo "  audit          → calculer l'audit de couverture/fraîcheur"
	@echo "  clean          → supprimer les fichiers de données"

.PHONY: fetch
fetch: fetch-seq fetch-img fetch-obj
	@echo "[fetch] chaîne complète terminée"

env:
	@if [ ! -f .env ]; then cp .env.example .env; echo "⚠️  .env créé. Pensez à éditer le token Mapillary."; fi

fetch-seq: env
	$(PY) -m src.mapillary.fetch_sequences

fetch-img: env
	$(PY) -m src.mapillary.fetch_images

fetch-obj: env
	$(PY) -m src.mapillary.fetch_detections --out "data/uc_mapillary.gpkg" --layer "mly_detections_px"

audit:
	$(PY) -m src.analysis.audit_couverture

clean:
	rm -rf data/uc_mapillary.gpkg data/scratch/*


