UV ?= uv
RUN_DEV := $(UV) run --locked --group dev
RUN_PYTHON := $(UV) run --locked python

.PHONY: install streamlit format lint lint-fix typecheck test validate-input validate-output

HARNESS ?=
DATA_PATH ?=
RUN_DIR ?=

install:
	$(UV) sync --locked --group dev

format:
	$(RUN_DEV) ruff format .

lint:
	$(RUN_DEV) ruff check .

lint-fix:
	$(RUN_DEV) ruff check . --fix

typecheck:
	$(RUN_DEV) ty check

test:
	$(RUN_DEV) pytest

streamlit:
	$(RUN_DEV) streamlit run results_viewer/app.py --server.address 127.0.0.1 --server.headless true

validate-input:
	@test -n "$(HARNESS)" || (echo "HARNESS is required, e.g. make validate-input HARNESS=run" && exit 2)
	$(RUN_PYTHON) shared/scripts/validate_eval_input.py --harness $(HARNESS) $(if $(DATA_PATH),--data-path "$(DATA_PATH)",)

validate-output:
	@test -n "$(HARNESS)" || (echo "HARNESS is required, e.g. make validate-output HARNESS=run" && exit 2)
	$(RUN_PYTHON) shared/scripts/validate_eval_output.py --harness $(HARNESS) $(if $(RUN_DIR),--run-dir "$(RUN_DIR)",)
