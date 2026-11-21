# LumiGrid — Distributed Electricity Trading Engine (Mockup)

**LumiGrid** is a Python-based regional electricity trading engine mockup built with **FastAPI**, **SQLAlchemy**, **Alembic**, **PostgreSQL**, **TimescaleDB**, and **Apache Kafka**, orchestrated with **Docker Compose**.

> **Prototype disclaimer:** This repository is a local demonstration and architectural mockup. It does not implement user authentication/authorization, real payment processing, smart-meter hardware integration, or live grid control, and is not suitable for a regulated electricity marketplace.

---

## Features

- **Smart-meter simulator (`lumigrid.simulator`)**: Publishes deterministic 15-minute UTC interval readings (`ReadingEvent`) to regional Kafka topics (`DEMO` accelerated mode or 15-minute normal mode).
- **Kafka reading consumer (`lumigrid.ingestion`)**: Validates devices/regions, writes readings idempotently to TimescaleDB, and commits Kafka offsets only after DB persistence.
- **Trading engine (`lumigrid.trading`)**: Claims completed intervals (`interval_runs`), computes net kWh positions, generates buy/sell orders, matches regional orders by price-time priority, and executes atomic ACID settlements in PostgreSQL.
- **Read-only inspection API (`lumigrid.api`)**: Exposes FastAPI endpoints to inspect participants, wallets, orders, trades, interval runs, and regional summaries.
- **Multi-region isolation**: Configurable via `REGION_ID` (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND`) with independent regional stacks in [compose.multiregion.yaml](compose.multiregion.yaml).

---

## Quick Start (Docker Compose)

1. **Create your environment file:**
   ```bash
   cp .env.example .env
   ```

2. **Build and start the stack:**
   ```bash
   docker compose up -d --build api reading-consumer meter-simulator trading-engine
   ```
   *(The `init-db` service automatically runs `alembic upgrade head` and `python scripts/seed_database.py` before starting the application services.)*

3. **Observe logs and verify readings/trading:**
   ```bash
   docker compose ps
   docker compose logs -f trading-engine
   ```

4. **Query the inspection API (`http://localhost:8000`):**
   ```bash
   curl -s http://localhost:8000/health
   curl -s http://localhost:8000/v1/participants
   curl -s http://localhost:8000/v1/orders
   curl -s http://localhost:8000/v1/trades
   curl -s http://localhost:8000/v1/intervals
   curl -s http://localhost:8000/v1/regions/SOUTH_WEST_FINLAND/summary
   ```
   Interactive OpenAPI documentation is available at `http://localhost:8000/docs`.

5. **Run the automated test suite in Docker:**
   ```bash
   docker compose up --force-recreate test
   ```
   > **Note:** Integration tests reset and clean database tables. To resume the live demo afterward, re-seed the database:
   > ```bash
   > docker compose up init-db
   > ```

6. **Reset the environment:**
   ```bash
   docker compose down -v
   ```

---

## Multi-Region Deployment

To run independent stacks for `SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, and `SOUTH_EAST_FINLAND` simultaneously:
```bash
docker compose -f compose.multiregion.yaml up -d --build
```

---

## Design Assumptions & Mockup Simplifications

- **Single transactional PostgreSQL + TimescaleDB per region:** Participants, installations, devices, wallets, orders, trades, wallet ledger, and interval runs share one PostgreSQL database (`lumigrid_market`) so trade settlement executes in a single ACID transaction. Readings live in a separate TimescaleDB database (`lumigrid_readings`).
- **Consumption `METER` device type:** Added alongside `GENERATOR` and `BATTERY` so each participant has one designated consumption meter.
- **Battery `discharged_kwh` field:** Explicitly distinguishes discharged supply from `stored_energy_kwh` (state of charge).
- **Timeout-and-exclusion policy:** If a participant's active device readings do not all arrive before `INTERVAL_TIMEOUT_SECONDS`, that participant is excluded from the interval rather than treating missing readings as zero.
- **Matching & pricing rules:** Sell orders are priced via weighted average of contributing supplying devices (with local consumption allocated proportionally), matched in ascending price / creation-time / order-ID order, and executed at the seller's asking price. Unmatched remainders are marked `EXPIRED` at interval end.
- **Rounding policy:** Energy quantities are rounded to `0.0001` kWh and monetary amounts to `0.000001` EUR using `ROUND_HALF_UP` (`Decimal`).

For module details, see [ARCHITECTURE.md](ARCHITECTURE.md). For test details, see [TESTS.md](TESTS.md).
