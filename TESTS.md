# Tests Documentation

The **DIS‑P2** project includes a comprehensive test suite located in the `tests/` directory. The tests are organized by functional area and ensure correctness of the ingestion pipeline, simulation engine, trading logic, and overall integration.

## Test Structure

```
tests/
├── test_idempotency.py      # Guarantees operations are idempotent where required
├── test_matching.py         # Tests the order matching engine
├── test_positions.py        # Verifies position calculations and updates
├── test_concurrency.py      # Checks thread‑safety and concurrent order handling
├── test_integration.py      # End‑to‑end tests with API and database
├── test_orders.py           # Validates order generation strategies
├── test_settlement.py       # Ensures correct settlement of trades
└── test_...                 # Additional focused unit tests
```

## Running the Tests

```bash
# Run all tests with verbose output
pytest -v
```

You can run a subset of tests by specifying the file or marker, for example:

```bash
pytest -v tests/test_matching.py          # Only matching engine tests
pytest -m "slow"                         # Tests marked as slow
```

## Key Test Areas

### 1. **Idempotency (`test_idempotency.py`)**
- Confirms that repeated processing of the same market data does not create duplicate records.
- Validates safe re‑execution of ingestion steps.

### 2. **Order Matching (`test_matching.py`)**
- Tests price‑time priority matching logic.
- Covers edge cases such as partial fills, market vs limit orders, and order cancellation.

### 3. **Position Calculation (`test_positions.py`)**
- Ensures accurate per‑account position updates after each trade.
- Checks handling of margin and leverage constraints.

### 4. **Concurrency (`test_concurrency.py`)**
- Simulates multiple threads submitting orders simultaneously.
- Verifies that the matching engine remains thread‑safe and free of race conditions.

### 5. **Integration (`test_integration.py`)**
- Boots an in‑memory SQLite database and the FastAPI server.
- Executes a full workflow: ingest data → run simulation → place orders → settle trades.
- Asserts final account balances match expected outcomes.

### 6. **Order Generation (`test_orders.py`)**
- Checks that the `order_generator` produces valid orders according to configured strategies.
- Validates order attributes such as price, quantity, and timestamps.

### 7. **Settlement (`test_settlement.py`)**
- Verifies that trades are correctly settled, balances updated, and settlement records written.
- Tests edge cases like insufficient funds and settlement rollbacks.

## Adding New Tests

1. **Create a new file** in `tests/` prefixed with `test_`.
2. **Use pytest fixtures** from `tests/conftest.py` for shared setup (e.g., database session, API client).
3. **Mark long‑running or external‑resource tests** with `@pytest.mark.slow` to allow selective execution.
4. **Run the full suite** locally before committing to ensure no regressions.

---

For more details on the project architecture, refer to the [Architecture documentation](ARCHITECTURE.md). The main project overview is available in the **README**.
