# Hanzo Agent Python Examples

Runnable examples demonstrating single-agent workflows, multi-agent handoffs, guardrails, streaming, custom model providers, and tool integrations on Python 3.12+.

## Prerequisites

Install the package and test dependencies in a Python 3.12+ virtual environment:

```bash
uv venv
uv pip install -e . pytest pytest-asyncio rich
```

### Optional Example Requirements

- **Research Bot (`examples/research_bot/`)**: Requires `rich` for console formatting.
- **Custom Model Providers (`examples/model_providers/`)**: Require `EXAMPLE_BASE_URL`, `EXAMPLE_API_KEY`, and `EXAMPLE_MODEL_NAME` environment variables before importing or running.
- **Computer Use (`examples/tools/computer_use.py`)**: Requires the optional `playwright` package (`uv pip install playwright`).

## Running Smoke Tests

Run the mocked smoke test suite locally without making external network calls:

```bash
pytest tests/test_examples_smoke.py -v
```
