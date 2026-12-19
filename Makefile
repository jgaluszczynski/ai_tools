.PHONY: lint format check-all lint/all install test

# Run all checks
check-all: lint format

lint/all: check-all

test:
	node har_recorder/test/parity_test.mjs
	poetry run pytest cursor_skills/coding_model_preflight/tests cursor_skills/review_ensemble/tests cursor_skills/backlog_link/tests
	# Separate run: claude_skills reuses the script and test module names.
	poetry run pytest -p no:cacheprovider claude_skills/review_ensemble/tests
	poetry run pytest -p no:cacheprovider claude_skills/slide_deck/tests
	poetry run pytest -p no:cacheprovider cursor_skills/workday/tests

# Run linting tools
lint:
	poetry run flake8 .
	poetry run isort --check .
	poetry run black --check .

# Format code
format:
	poetry run isort .
	poetry run black .
