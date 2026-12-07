PY ?= .venv/bin/python

.PHONY: install lint types test check run capmap

install:
	uv pip install --python $(PY) -r requirements-dev.txt

lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

types:
	$(PY) -m mypy

test:
	$(PY) -m pytest -q

check: lint types test capmap-check

capmap-check:
	$(PY) scripts/capmap.py --check

run:
	$(PY) -m uvicorn scout.web.app:app --reload

capmap:
	$(PY) scripts/capmap.py
