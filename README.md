# DIS-P2

**DIS‑P2** is a Python‑based trading simulation platform built with FastAPI, SQLAlchemy, and a modular architecture for ingestion, simulation, and trading components.

## Features
- REST API (`lumigrid.api`)
- Data ingestion pipeline (`lumigrid.ingestion`)
- Market simulator (`lumigrid.simulator`)
- Trading engine with order generation, matching, and settlement (`lumigrid.trading`)
- Comprehensive test suite (`tests/`)

## Quick Start
```bash
# Install dependencies
pip install -r requirements.txt

# Initialise the database
scripts/seed_database.py

# Run the API server
uvicorn lumigrid.api.main:app --reload
```

For more details on the system architecture, see the [Architecture documentation](ARCHITECTURE.md).

## Running Tests
```bash
pytest -v
```

Detailed test information is available in the [Tests documentation](TESTS.md).
