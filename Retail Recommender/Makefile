.PHONY: train export test build smoke
PYTHON ?= python3
DATA ?= data

train:
	$(PYTHON) train.py --data "$(DATA)"

export:
	$(PYTHON) export.py

test:
	$(PYTHON) -m unittest discover -s tests -v

build:
	docker build -t retail-rec:local service

smoke:
	$(PYTHON) tests/smoke.py http://127.0.0.1:8090
