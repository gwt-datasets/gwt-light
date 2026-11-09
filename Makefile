PYTHON ?= python3
DATASET_PATH ?= data/GWT-Verified.jsonl
ANALYSIS_PATH ?= data/analysis_results.json

.PHONY: run light-dataset

run:
	$(PYTHON) src/main.py \
		--metric-profile bdd \
		--dataset-path $(DATASET_PATH) \
		--analysis-path $(ANALYSIS_PATH) \
		--universe-scope dataset \
		--output-path output/GWT-Light.jsonl \
		--summary-path output/GWT-Light-Summary.json

light-dataset: run