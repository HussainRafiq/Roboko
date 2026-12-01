.PHONY: setup run test lint
setup:
	./setup.sh --no-start
run:
	.venv/bin/roboko serve
test:
	.venv/bin/pytest
lint:
	.venv/bin/ruff check src tests
