# Night Watch - Byte City / RUET CSE Fest 2K27 / Mission 01
.PHONY: help install lint format typecheck test coverage replay smoke keepalive check clean

PY ?= python3
BASE ?= http://127.0.0.1:8000
NIGHT ?= problem_set/Night_Watch_Night_0.json

help:
	@echo "make install   - install the package with dev extras"
	@echo "make lint      - ruff check"
	@echo "make format    - ruff format"
	@echo "make typecheck - mypy (strict) on src/"
	@echo "make test      - pytest"
	@echo "make coverage  - pytest with a coverage report"
	@echo "make replay    - replay the practice night against BASE"
	@echo "make smoke     - replay the practice night against a live URL (BASE=...)"
	@echo "make keepalive - ping BASE once (keeps a sleeping host awake)"
	@echo "make check     - lint + typecheck + test"
	@echo "make clean     - remove caches"

install:
	$(PY) -m pip install -e ".[dev]"

lint:
	$(PY) -m ruff check .

format:
	$(PY) -m ruff format .

typecheck:
	$(PY) -m mypy src/nightwatch

test:
	$(PY) -m pytest -q

coverage:
	$(PY) -m pytest -q --cov=nightwatch --cov-report=term-missing

replay:
	$(PY) scripts/replay_night.py $(NIGHT) --base $(BASE)

smoke:
	./scripts/smoke_test.sh $(BASE)

keepalive:
	./scripts/keepalive.sh $(BASE)

check: lint typecheck test

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache .coverage coverage.xml
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
