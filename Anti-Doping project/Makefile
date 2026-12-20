IMAGE ?= anti-doping:local
PYTHON ?= python3

.PHONY: build test verify

build:
	docker build -t $(IMAGE) service

test: build
	$(PYTHON) tests/test_integrity.py
	@set -eu; \
	cid=$$(docker run -d --rm -p 127.0.0.1::8000 $(IMAGE)); \
	trap 'docker stop "$$cid" >/dev/null' EXIT; \
	$(PYTHON) tests/test_api.py "http://$$(docker port "$$cid" 8000/tcp)"

verify:
	$(PYTHON) tests/test_models.py
