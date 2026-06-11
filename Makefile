.DEFAULT_GOAL := help

VENV   := .venv
PYTHON := $(VENV)/bin/python
PIP    := $(VENV)/bin/pip

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

.PHONY: install
install: $(VENV)/bin/activate  ## Install package + dev dependencies
$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip -q
	$(PIP) install -e ".[dev]" -q
	@echo "✓ Environment ready. Activate with: source $(VENV)/bin/activate"

# ---------------------------------------------------------------------------
# Quality gates — run all three before every commit
# ---------------------------------------------------------------------------

.PHONY: lint
lint:  ## Check code with ruff
	$(VENV)/bin/ruff check alarm_clock/ tests/

.PHONY: format
format:  ## Auto-format with ruff
	$(VENV)/bin/ruff format alarm_clock/ tests/

.PHONY: typecheck
typecheck:  ## Static analysis with mypy
	$(VENV)/bin/mypy alarm_clock/

.PHONY: test
test:  ## Run test suite
	$(VENV)/bin/pytest tests/ -v

.PHONY: cov
cov:  ## Run tests with coverage report
	$(VENV)/bin/pytest tests/ --cov=alarm_clock --cov-report=term-missing

.PHONY: check
check: lint typecheck test  ## Run all quality gates (CI equivalent)

# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

.PHONY: clean
clean:  ## Remove build artefacts and caches
	rm -rf $(VENV) dist build .eggs *.egg-info
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -name ".coverage" -delete 2>/dev/null || true

.PHONY: run
run:  ## Start the alarm monitor
	$(VENV)/bin/alarm run

.PHONY: help
help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'
