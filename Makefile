PYTHON ?= python3

.PHONY: validate fastcheck quotes test-pipeline embed reconcile plan build-site budget test all

validate:
	$(PYTHON) -m countdb validate

# Contribution checks (docs/MODERATION.md): only the changed ledger files, against the full registries,
# in seconds. `make fastcheck` checks what this branch adds over origin/main; FILES=... names files instead.
BASE ?= origin/main
FILES ?=

fastcheck:
	$(PYTHON) -m countdb validate --fast $(if $(FILES),$(FILES),--base $(BASE))

# Fetches each cited page once and looks for the verbatim excerpt (network; never works around a block).
quotes:
	$(PYTHON) -m countdb quotes $(if $(FILES),$(FILES),`git diff --name-only --diff-filter=AM $(BASE)...HEAD -- 'ledger/*.json'`)

# The pipeline's own tests: a tiny repository and local fixtures, no ledger, no network (a few seconds).
test-pipeline:
	$(PYTHON) -m unittest discover -s tests -p 'test_fastcheck.py' -v
	$(PYTHON) -m unittest discover -s tests -p 'test_quotes.py' -v
	$(PYTHON) -m unittest discover -s tests -p 'test_intake.py' -v
	$(PYTHON) -m unittest discover -s tests -p 'test_review_gate.py' -v
	$(PYTHON) -m unittest discover -s tests -p 'test_workflows.py' -v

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
