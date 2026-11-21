# Tests Documentation

The automated test suite lives in `tests/` and uses **pytest**.

## Test Structure

- [tests/test_positions.py](tests/test_positions.py): Pure-Python unit tests for net energy position calculation (surplus, deficit, zero balance, battery discharge, generator capacity limits, inactive devices).
- [tests/test_orders.py](tests/test_orders.py): Unit tests for weighted-average sell pricing, buy/sell order generation, and disabled buy/sell flags.
- [tests/test_matching.py](tests/test_matching.py): Pure-Python unit tests for the A/B/C reference scenario, self-trade prevention, regional isolation, and affordable partial fills.
- [tests/test_settlement.py](tests/test_settlement.py): PostgreSQL tests for atomic trade settlement, financial invariants, insufficient funds, order expiration, and stale device-price rejection.
- [tests/test_idempotency.py](tests/test_idempotency.py): Tests for duplicate reading ingestion, duplicate order prevention, completed-interval replay protection, and stale `PROCESSING` interval recovery.
- [tests/test_concurrency.py](tests/test_concurrency.py): Multi-threaded PostgreSQL tests verifying row-level locking prevents double-spending and order overfilling.
- [tests/test_integration.py](tests/test_integration.py): End-to-end tests against live PostgreSQL, TimescaleDB, and Kafka covering:
  - Kafka reading ingestion to TimescaleDB
  - Mandatory A/B/C reference scenario (A: `€0.72`, B: `€0.40`, C: `€3.88`, 2 trades, 5 kWh traded, `€1.12` volume, 1 kWh unmatched)
  - Completed-interval replay idempotency
  - Cross-region isolation (`SOUTH_WEST_FINLAND` vs `NORTH_FINLAND`)
  - Database-failure atomic rollback
  - Mid-processing engine crash/restart recovery

---

## Running Tests

### Using Docker Compose (recommended)
Starts/uses the `postgres`, `timescaledb`, `kafka`, and `init-db` services and runs `pytest -q` inside the `test` container:
```bash
docker compose up --force-recreate test
```

Run a specific test file:
```bash
docker compose run --rm test pytest -v tests/test_matching.py
```

> **Note:** `tests/test_integration.py` clears database tables between tests. If you want to continue inspecting the live demo afterward, re-seed the database:
> ```bash
> docker compose up init-db
> ```

### Locally (outside Docker)
With `postgres` (`5432`), `timescaledb` (`5433`), and `kafka` (`9094`) running and dev dependencies installed (`pip install -e ".[dev]"`):
```bash
pytest -v
```
