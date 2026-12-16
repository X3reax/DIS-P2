# Architecture and Repository Layout

The repository separates the Python services, browser SPA, database migrations,
developer scripts, tests, and project documentation. The code is grouped by
responsibility rather than by deployment container: the Global, Regional, and
Analysis APIs share models, schemas, configuration, and database helpers.

```text
.
├── backend/
│   ├── alembic/               # Alembic migrations (global, regional, readings)
│   └── lumigrid/
│       ├── api/               # Global Entry, Regional OLTP, Analysis APIs
│       ├── models/            # Global, market, and readings schemas
│       ├── schemas/           # API request/response and event schemas
│       ├── ingestion/         # Kafka readings consumer
│       ├── simulator/         # Mock smart-meter producer
│       └── trading/           # Interval handling, matching, settlement
├── docker/postgres/           # Primary/standby streaming replication scripts
├── frontend/                  # Browser SPA, served by the Global API
├── scripts/                   # Database seeders, fragmentation check, startup scripts
├── tests/                     # Unit, API, integration, seed, and concurrency tests
├── docs/                      # Design document and project guides
└── compose.multiregion.yaml   # Three-region local deployment (compose.yaml is deprecated)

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
   - Uses read-only SQLAlchemy sessions (`postgresql_readonly=True`) to serve participant historical summaries, cross-region market comparisons, energy source mixes, and REMIT price anomaly alerts.
   - `compose.multiregion.yaml` provisions dedicated asynchronous streaming replicas per region (`postgres-*-analysis` and `timescaledb-*-replica`) so OLAP queries never run on the live primary databases.

## Prototype gaps against the design document

The design document describes the target architecture. The current local prototype
implements its service boundaries, but not every deployment and storage detail:

| Design requirement | Current prototype |
| --- | --- |
| One independent Regional stack per region | `compose.multiregion.yaml` provides three isolated regional stacks (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND`). `compose.yaml` (single-region) is deprecated. |
| Separate Regional APIs, reachable through the Global API | Requests are routed through the Global API in the application. Compose also publishes Regional API host ports for local development. |
| Internal databases and Kafka are accessed only by their designated services | Regional services are separated into per-region Docker bridge networks (`net-south-west`, `net-north`, `net-south-east`, `net-global`), though Compose publishes host ports for local development/debugging. |
| Separate regional OLTP databases and synchronous (eager) standby replication | Each region combines market OLTP tables into one PostgreSQL database alongside TimescaleDB. Streaming standbys (`postgres-*-standby`, `postgres-global-standby`) and Analysis replicas (`postgres-*-analysis`, `timescaledb-*-replica`) are provisioned, but all WAL streaming is asynchronous (no `synchronous_standby_names` or automatic failover). |
| Stateless Global API runs as several instances | The API is stateless, but `compose.multiregion.yaml` starts one instance. |

These are deployment/storage gaps, not reasons to split the shared Python package:
the `api/`, `models/`, `schemas/`, and service directories make the logical layers
explicit while keeping shared code in one installable package.
