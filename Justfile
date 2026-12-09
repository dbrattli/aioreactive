default: check

# Install the project, including the dependencies of the examples.
install:
    uv sync --group examples

# Run the test suite.
test:
    uv run pytest

# Run formatting, linting and type-checking.
lint:
    uv run pre-commit run --all-files --show-diff-on-failure

# Scan the library with Energy State Analyzer; keep the version in step with CI.
analyze:
    npx --yes energy-state-analyzer@2.0.0 aioreactive --report human

# Run the same validation expected before opening a pull request.
check: lint test

# Build the source and wheel distributions.
build:
    uv build
