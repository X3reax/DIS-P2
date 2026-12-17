# Tests Documentation

The automated test suite lives in `../tests/` and uses **pytest**. Run the commands below from the repository root.

## Test Structure

### Unit, API, and Seed Tests (no external services required)

- [test_positions.py](../tests/test_positions.py): Pure-Python unit tests for net energy position calculation.
- [test_orders.py](../tests/test_orders.py): Unit tests for weighted-average sell pricing, buy/sell order generation, and disabled buy/sell flags.
- [test_matching.py](../tests/test_matching.py): Pure-Python unit tests for the A/B/C reference scenario, self-trade prevention, regional isolation, and affordable partial fills.
- [test_auth_and_rbac.py](../tests/test_auth_and_rbac.py): PBKDF2-SHA256 password hashing, HS256 JWT verification, optimistic profile locking (`409 Conflict`), RBAC enforcement (`403 Forbidden`), and immutable `ActionPerformed` audit logging.
- [test_regional_api.py](../tests/test_regional_api.py): Regional device CRUD, optimistic concurrency control, live dashboard telemetry, summary CO₂/market stats, anonymized participant trades, and GDPR anonymization.
- [test_wallet_monthly_reset.py](../tests/test_wallet_monthly_reset.py): Monthly wallet reset logic (`REFUND`/`INVOICE`/`ZERO`) and regional wallet endpoints.
- [test_analysis_replica_errors.py](../tests/test_analysis_replica_errors.py): Regional replica outage handling and isolation in the Analysis Layer API.
- [test_simulator.py](../tests/test_simulator.py): Interval alignment and Kafka event serializer/deserializer behavior.
- [tests/seed/](../tests/seed/): Deterministic regional, global, readings, and orchestration seeder tests.

### Database & Kafka Integration Tests

- [test_global_and_analysis.py](../tests/test_global_and_analysis.py): End-to-end Global API -> Regional API -> Read-Only Analysis Layer -> Frontend SPA routing tests.
- [test_settlement.py](../tests/test_settlement.py), [test_idempotency.py](../tests/test_idempotency.py), [test_concurrency.py](../tests/test_concurrency.py), [test_integration.py](../tests/test_integration.py): Live PostgreSQL, TimescaleDB, and Kafka integration & concurrency tests.

## Running Tests

Run unit, API, and seed tests directly with `pytest`:

```bash
pytest -v tests/test_positions.py tests/test_orders.py tests/test_matching.py \
  tests/test_auth_and_rbac.py tests/test_regional_api.py tests/test_wallet_monthly_reset.py \
  tests/test_analysis_replica_errors.py tests/test_simulator.py tests/seed/
```

Database and Kafka integration tests use `tests/fixtures/scenario.py`, which enforces dedicated `lumigrid_test_*` databases configured via:

- `TEST_GLOBAL_DATABASE_URL` (`lumigrid_test_global`)
- `TEST_MARKET_DATABASE_URLS` (`lumigrid_test_market_south_west`, `lumigrid_test_market_north`, `lumigrid_test_market_south_east`)
- `TEST_READINGS_DATABASE_URLS` (`lumigrid_test_readings_south_west`, `lumigrid_test_readings_north`, `lumigrid_test_readings_south_east`)
- `KAFKA_BOOTSTRAP_SERVERS`

Never point integration tests at the demo databases created by `compose.yaml`.
