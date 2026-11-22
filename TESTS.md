# Tests Documentation

The automated test suite lives in `tests/` and uses **pytest** inside Docker Compose.

## Test Structure

- [tests/test_positions.py](tests/test_positions.py): Pure-Python unit tests for net energy position calculation.
- [tests/test_orders.py](tests/test_orders.py): Unit tests for weighted-average sell pricing, buy/sell order generation, and disabled buy/sell flags.
- [tests/test_matching.py](tests/test_matching.py): Pure-Python unit tests for the A/B/C reference scenario, self-trade prevention, regional isolation, and affordable partial fills.
- [tests/test_auth_and_rbac.py](tests/test_auth_and_rbac.py): PBKDF2-SHA256 password hashing, HS256 JWT verification, optimistic profile locking (`409 Conflict`), RBAC enforcement (`403 Forbidden`), and immutable `ActionPerformed` audit logging.
- [tests/test_regional_api.py](tests/test_regional_api.py): Regional device CRUD, optimistic concurrency control, live dashboard telemetry, summary CO₂/market stats, anonymized participant trades, and GDPR anonymization.
- [tests/test_global_and_analysis.py](tests/test_global_and_analysis.py): End-to-end Global API -> Regional API -> Read-Only Analysis Layer -> Frontend SPA routing tests.
- [tests/test_settlement.py](tests/test_settlement.py), [tests/test_idempotency.py](tests/test_idempotency.py), [tests/test_concurrency.py](tests/test_concurrency.py), [tests/test_integration.py](tests/test_integration.py): Live PostgreSQL, TimescaleDB, and Kafka integration & concurrency tests.

## Running Tests in Docker

Starts/uses `postgres`, `postgres-global`, `timescaledb`, `kafka`, `init-db`, and `init-global-db` and runs `pytest -q` inside the `test` container:

```bash
docker compose up --force-recreate test
```

Run a specific test file:
```bash
docker compose run --rm test pytest -v tests/test_global_and_analysis.py
```
