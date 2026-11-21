# Architecture Overview

The **DIS‑P2** project is organized into several logical modules, each responsible for a specific part of the trading simulation pipeline.

```
lumigrid/
├── api/               # FastAPI entry points and request handling
├── ingestion/         # Data ingestion, consumer for external feeds
├── simulator/         # Core market simulation engine
└── trading/           # Trading logic: order generation, matching, settlement
```

## Core Modules

### `lumigrid.api`
- Provides the HTTP API surface using **FastAPI**.
- Entry point: `lumigrid/api/main.py` exposing routes for market data, order submission, and status queries.
- Depends on the `trading` and `simulator` layers to fetch live state.

### `lumigrid.ingestion`
- Contains the **consumer** that reads market data from external sources (e.g., CSV, Kafka).
- Transforms raw data into **SQLAlchemy** models defined in `lumigrid/models.py`.
- Populates the database via `lumigrid/database.py`.

### `lumigrid.simulator`
- Implements the market **simulation loop**.
- Generates synthetic price updates and feeds them to the trading engine.
- Configurable via `lumigrid/config.py` (tick size, latency, etc.).

### `lumigrid.trading`
- **Order Generation** (`order_generator.py`): creates test orders based on configurable strategies.
- **Matching Engine** (`matching_engine.py`): matches buy/sell orders using price‑time priority.
- **Position Calculator** (`position_calculator.py`): maintains per‑account positions.
- **Settlement** (`settlement.py`): finalises trades, updates balances, and records settlements.
- **Interval Manager** (`interval_manager.py`): orchestrates time‑based events in the simulation.

## Database Layer

- `lumigrid/models.py` defines the SQLAlchemy ORM models (Account, Order, Trade, etc.).
- `lumigrid/database.py` sets up the engine and session management.
- Migrations are managed via **Alembic** (`migrations/` directory).

## Configuration

- Global settings live in `lumigrid/config.py` and are loaded from environment variables or a `.env` file.
- Example configuration values include:
  - `DATABASE_URL`
  - `SIMULATION_TICK_MS`
  - `ORDER_RATE`

## Testing Strategy

- Unit tests for individual components live under `tests/`.
- Integration tests spin up the API server and a temporary SQLite database.
- Concurrency tests validate thread‑safe handling of order matching.

## Extensibility

- New ingestion sources can be added by implementing a consumer conforming to the `BaseConsumer` interface.
- Additional trading strategies are plug‑in‑compatible via the `order_generator` module.
- The simulator can be scaled horizontally by running multiple instances sharing the same database.

---

For a concise overview of the project goals, see the **README**. For deeper details on the test suite, refer to the [Tests documentation](TESTS.md).
