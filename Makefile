PYTHON ?= python3
.PHONY: test run init docker
init:
	bash tools/init-env.sh
test:
	$(PYTHON) -m pytest -q
run:
	$(PYTHON) -m uvicorn server.main:create_app --factory --host 127.0.0.1 --port 8000 --workers 1
docker:
	docker compose up -d --build

.PHONY: idol-test
idol-test:
	$(PYTHON) -m pytest -q tests/test_idol.py

.PHONY: unisharp-test
unisharp-test:
	$(PYTHON) -m pytest -q tests/test_unisharp.py
