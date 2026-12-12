PY ?= python3
export PYTHONPATH := src

data:
	$(PY) data/generate_healthcare.py --out data/healthcare --seed 7

test:
	$(PY) -m pytest -q

demo: data
	$(PY) -m recon run --config configs/healthcare.yaml --as-of 2026-06-30 --truth data/healthcare/truth.csv --out out/healthcare
	$(PY) -m recon trace --out out/healthcare --top 1

clean:
	rm -rf out store

.PHONY: data test demo clean
