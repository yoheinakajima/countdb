PYTHON ?= python3

.PHONY: validate embed reconcile plan build-site budget test all

validate:
	$(PYTHON) -m countdb validate

embed:
	$(PYTHON) -m countdb embed

reconcile:
	$(PYTHON) -m countdb reconcile

plan:
	$(PYTHON) -m countdb plan

build-site:
	$(PYTHON) -m countdb build-site
	$(PYTHON) scripts/check_site_budget.py

# Sizes of site/data against the atlas budgets (also run after every build-site).
budget:
	$(PYTHON) scripts/check_site_budget.py

test:
	$(PYTHON) -m unittest discover -s tests -v

# build-site runs embed, reconcile and plan itself and writes every output
# (derived/, queue/frontier.jsonl, queue/summary.json, site/data/), so `all`
# runs each step once. None of those outputs are committed; see .gitignore.
# The test suite re-validates the whole ledger unless told the run already did (make all, CI).
all: validate build-site
	COUNTDB_LEDGER_VALIDATED=1 $(MAKE) test
