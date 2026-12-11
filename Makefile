PYTHON ?= python3

.PHONY: validate embed reconcile plan build-site test all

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

test:
	$(PYTHON) -m unittest discover -s tests -v

all: validate embed reconcile plan build-site test
