# Architecture Overview

**LumiGrid (DIS-P2)** is organized cleanly into `backend/lumigrid/` (Python services) and `frontend/` (zero-build-step SPA):

```text
backend/lumigrid/
├── config.py                  # Pydantic settings (Global/Regional DBs, JWT, region routing, Decimal rounding)
├── database.py                # SQLAlchemy engines/sessions (Global PG, Regional Market PG, TimescaleDB)
├── auth.py                    # PBKDF2-SHA256 password hashing, HS256 JWT, RBAC dependencies
├── models/
│   ├── global_models.py       # User, Administrator, AdministratorAction, ActionPerformed
│   ├── market_models.py       # MarketParticipant, Installation, Device, Wallet, Order, Trade, WalletLedger, IntervalRun
│   └── readings_models.py     # Reading (TimescaleDB hypertable)
├── schemas/
│   ├── auth.py                # Login, Register, TokenResponse, Profile schemas
│   ├── events.py              # ReadingEvent (Kafka payload)
│   ├── market.py              # Participant, Device CRUD, Dashboard, Summary, AnonymizedTrade schemas
│   └── admin.py               # AdminOverview, UserManagement, AuditLog, AnalysisOverview schemas
├── api/
│   ├── global_app.py          # Global Entry Layer API (Auth, RBAC, Audit Log, Regional/Analysis routing, Frontend SPA)
│   ├── regional_app.py        # Regional OLTP API (Participants, Devices, Wallets, Orders, Trades, Dashboard)
│   ├── analysis_app.py        # Read-only Analysis Layer API (OLAP cross-region & historical analytics)
│   ├── queries.py             # Shared SQLAlchemy telemetry & summary aggregation helpers
│   └── main.py                # Backward-compatible entrypoint exporting Regional API
├── ingestion/
│   └── consumer.py            # Kafka consumer, DeviceValidator, idempotent TimescaleDB writer
├── simulator/
│   └── main.py                # Smart-meter simulator publishing ReadingEvent JSON to Kafka
└── trading/
    ├── main.py                # Trading engine loop
    ├── interval_manager.py    # Interval discovery, completeness check, claiming, recovery
    ├── position_calculator.py # Net kWh position & device-limit validation
    ├── order_generator.py     # Weighted-price calculation & idempotent order persistence
    ├── matching_engine.py     # Deterministic price-time matching algorithm
    └── settlement.py          # Single-transaction ACID trade settlement & row locking

frontend/
├── index.html                 # Single-page application shell
├── css/styles.css             # Design system matching LumiGrid mockups
└── js/
    ├── app.js                 # Auth-aware router, shell, profile/GDPR modal, admin search
    ├── api.js                 # Global API HTTP client
    ├── charts.js              # Pure SVG charts (sparklines, area, pie, donut, price trend, Finland map)
    └── views/                 # login.js, dashboard.js, devices.js, summary.js, admin.js
```

---

## Core Services & Data Flow

1. **Global Entry Layer (`lumigrid.api.global_app`)**:
   - Serves the Frontend SPA and exposes `/api/v1/*` REST endpoints.
   - Authenticates users against the **Global PostgreSQL (`lumigrid_global`)** database, issues HS256 JWTs, and derives `user_id`, `role`, `region_id`, and `admin_level` strictly from the token.
   - Routes live participant/admin requests to the user's **Regional API**, routes historical/analytical queries to the **Analysis Layer API**, and writes immutable `ActionPerformed` audit logs only after regional mutations succeed.

2. **Regional Layer (`meter-simulator`, `reading-consumer`, `trading-engine`, `regional-api`)**:
   - Each region (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND`) runs an independent stack with its own PostgreSQL (`lumigrid_market`), TimescaleDB (`lumigrid_readings`), and Kafka broker.
   - `trading-engine` claims completed intervals, computes net positions, generates orders, matches regionally, and settles trades in one PostgreSQL ACID transaction.

3. **Read-Only Analysis Layer (`lumigrid.api.analysis_app`)**:
   - Connects to regional databases in read-only mode (`postgresql_readonly=True`) to serve participant historical summaries, cross-region market comparisons, energy source mixes, and REMIT price anomaly alerts without locking live trading.
