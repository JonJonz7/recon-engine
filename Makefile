PY ?= python3
export PYTHONPATH := src
ASOF := 2026-06-30

# mid-size data (about 1 minute to generate, ~175 MB on disk)
data:
	$(PY) data/generators/healthcare.py --out data/healthcare
	$(PY) data/generators/freight.py --out data/freight
	$(PY) data/generators/fintech.py --out data/fintech

# small data, for a quick look
data-small:
	$(PY) data/generators/healthcare.py --out data/healthcare --clinics 2
	$(PY) data/generators/freight.py --out data/freight --loads-per-day 25
	$(PY) data/generators/fintech.py --out data/fintech --orders-per-day 40

test:
	$(PY) -m pytest -q

run:
	$(PY) -m recon run --config configs/healthcare.yaml --as-of $(ASOF) --truth data/healthcare/truth.csv --monitor-truth data/healthcare/monitor_truth.csv --out out/healthcare
	$(PY) -m recon run --config configs/healthcare_deposits.yaml --as-of $(ASOF) --truth data/healthcare/truth_deposits.csv --out out/healthcare_deposits
	$(PY) -m recon run --config configs/freight.yaml --as-of $(ASOF) --truth data/freight/truth.csv --monitor-truth data/freight/monitor_truth.csv --out out/freight
	$(PY) -m recon run --config configs/fintech.yaml --as-of $(ASOF) --truth data/fintech/truth.csv --out out/fintech

rules:
	$(PY) -m recon test-rules rules/healthcare.cases.yaml rules/fintech.cases.yaml

demo-rules:
	$(PY) -m recon demo-rules

demo: data run
	$(PY) -m recon trace --out out/healthcare --top 1

clean:
	rm -rf out store

.PHONY: data data-small test run demo rules demo-rules clean
