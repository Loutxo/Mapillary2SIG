.PHONY: env fetch-seq fetch-img fetch-obj audit clean

PY=python

env:
	@if [ ! -f .env ]; then cp .env.example .env; echo "⚠️  .env créé. Pensez à éditer le token Mapillary."; fi

fetch-seq: env
	$(PY) -m src.mapillary.fetch_sequences

fetch-img: env
	$(PY) -m src.mapillary.fetch_images

fetch-obj: env
	$(PY) -m src.mapillary.fetch_detections

audit:
	$(PY) -m src.analysis.audit_couverture

clean:
	rm -rf data/uc_mapillary.gpkg data/scratch/*
