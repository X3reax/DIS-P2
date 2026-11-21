# Architecture Overview

**LumiGrid (DIS-P2)** is organized as a single Python package (`lumigrid/`) deployed as separate services via Docker Compose.

```text
lumigrid/
├── config.py          # Pydantic settings (REGION_ID, DB URLs, Kafka, timing) & Decimal rounding
├── database.py        # SQLAlchemy engines/sessions for PostgreSQL and TimescaleDB
├── models.py          # ORM models for market DB (Base) and readings DB (ReadingsBase)
├── schemas.py         # Pydantic schemas for Kafka events and FastAPI responses
├── api/
│   └── main.py        # Read-only FastAPI inspection service
├── ingestion/
│   └── consumer.py    # Kafka consumer, DeviceValidator, idempotent TimescaleDB writer
├── simulator/
│   └── main.py        # Smart-meter simulator publishing ReadingEvent JSON to Kafka
└── trading/
    ├── main.py                # Trading engine loop
    ├── interval_manager.py    # Interval discovery, completeness check, claiming, recovery
    ├── position_calculator.py # Pure-Python net kWh position & device-limit validation
    ├── order_generator.py     # Weighted-price calculation & idempotent order persistence
    ├── matching_engine.py     # Pure-Python deterministic price-time matching algorithm
    └── settlement.py          # Single-transaction ACID trade settlement & row locking
```

---

## Core Services & Data Flow

1. **`meter-simulator` (`lumigrid.simulator.main`)**
   - Loads registered participants and active devices from PostgreSQL.
   - Generates deterministic 15-minute UTC interval `ReadingEvent` payloads (`DEMO` mode publishes every `DEMO_INTERVAL_SECONDS`, default `5`s; normal mode publishes every 15 minutes).
   - Publishes events to the regional Kafka topic `readings.<region_id_lowercase>`.

2. **`reading-consumer` (`lumigrid.ingestion.consumer`)**
   - Subscribes to `readings.<region_id_lowercase>`.
   - Validates JSON schema, UUIDs, non-negative energy values, and device ownership/region via `DeviceValidator`.
   - Inserts readings into TimescaleDB `readings` hypertable using `ON CONFLICT (device_id, interval_start) DO NOTHING`.
   - Commits Kafka offsets only after TimescaleDB persistence succeeds.

3. **`trading-engine` (`lumigrid.trading.main`)**
   - Polls TimescaleDB via `IntervalManager` for intervals not yet `COMPLETED` in PostgreSQL `interval_runs`.
   - Claims an interval atomically (`OPEN`/`FAILED` or stale `PROCESSING` lease recovery).
   - Excludes participants with incomplete device readings, calculates net positions (`produced + discharged - consumed`), and generates `BUY`/`SELL` orders idempotently (`uq_order_participant_side_interval`).
   - Runs pure-Python `match_orders()` within the region, then settles each `MatchProposal` in a single PostgreSQL transaction in `settlement.py`:
     - Locks `Order` rows (`FOR UPDATE`) in sorted order ID.
     - Locks `MarketParticipant` and `Wallet` rows (`FOR UPDATE`) in ascending participant ID order.
     - Rechecks permissions, remaining quantities, active supplying device prices, and buyer balance (computing affordable partial fills if needed).
     - Inserts immutable `Trade` and two equal-and-opposite `WalletLedger` rows, updates `Wallet` balances and `Order` statuses/remainders, and retries transient deadlock/serialization errors.
   - Expires unmatched order remainders and marks the `IntervalRun` as `COMPLETED`.

4. **`api` (`lumigrid.api.main`)**
   - Read-only FastAPI service querying PostgreSQL and TimescaleDB directly.
   - Exposes `/health`, `/v1/participants`, `/v1/participants/{participant_id}`, `/v1/participants/{participant_id}/wallet`, `/v1/orders`, `/v1/trades`, `/v1/intervals`, and `/v1/regions/{region_id}/summary`.
   - Intended for local debugging/demonstration only (no authentication/authorization layer).

---

## Database Layer

- **PostgreSQL (`lumigrid_market`)**: `market_participant`, `installation`, `device`, `wallet`, `orders`, `trades`, `wallet_ledger`, `interval_runs`. Managed with SQLAlchemy and Alembic (`migrations/`).
- **TimescaleDB (`lumigrid_readings`)**: `readings` hypertable partitioned by `interval_start` with unique constraint on `(device_id, interval_start)` and non-negative energy check constraints.
- **No distributed 2PC:** The trading engine reads finalized interval snapshots from TimescaleDB and performs all financial writes in one PostgreSQL ACID transaction.

---

## Multi-Region Independence

Each region (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND`) can run as an isolated stack with its own PostgreSQL, TimescaleDB, Kafka broker, simulator, consumer, trading engine, and API (see [compose.multiregion.yaml](compose.multiregion.yaml)). No cross-region trading or shared wallets exist.
