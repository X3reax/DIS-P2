# LumiGrid

LumiGrid is a local, distributed platform for simulating an energy market across
participants, administrators, and regions. It combines:

- FastAPI services;
- PostgreSQL for global and regional data;
- TimescaleDB for meter readings;
- Apache Kafka for simulator data streams;
- a trading engine that creates orders, matches them, and settles intervals;
- a web SPA built with JavaScript, HTML, and SVG.

> LumiGrid is a local demonstration prototype, not a production system or a
> platform for a regulated energy market.

## Quick start

### Requirements

- Docker;
- Docker Compose;
- an available local port `8000`.

## Local development setup

Use Python 3.14.2 for the validated local environment. Docker and Docker Compose
are required to run the platform services and test dependencies.

```bash
python -m pip install -r requirements.txt
python -m pip install pytest
```

Tests must use dedicated `lumigrid_test_*` databases only; never point tests at
the demo databases. `poppler-utils` is optional and only needed to extract text
from the design PDF for documentation work; the platform does not use it.

### Start the platform

```bash
cp .env.example .env
docker compose up -d --build
```

Open <http://localhost:8000>. `compose.yaml` starts independent stacks and streaming replicas for:

- `SOUTH_WEST_FINLAND`;
- `NORTH_FINLAND`;
- `SOUTH_EAST_FINLAND`.

For a lighter single-region local deployment (`SOUTH_WEST_FINLAND` by default):

```bash
docker compose -f compose.singleregion.yaml up -d --build
```

To stop the platform:

```bash
docker compose down
```

To also remove databases, simulated data, and persistent volumes:

```bash
docker compose down -v
```

## Sign in

The sign-in screen lists demo accounts. Select an account to fill in its email and
password, then click **Sign in**.

The password for all demo accounts is `password123`.

### Market participants

| User | Region | Devices |
| --- | --- | --- |
| Olavi Mäkinen (`olavi.makinen@lumigrid.fi`) | North Finland | Meter, battery |
| Juhani Korhonen (`juhani.korhonen@lumigrid.fi`) | South-East Finland | Meter, wind generator, battery |
| Matteo Vellei (`matteo.vellei@lumigrid.fi`) | South-West Finland | Meter, solar generator, battery |
| Andrea Laisa (`andrea.laisa@lumigrid.fi`) | North Finland | Meter, wind generator, battery |
| Antonio Oliva (`antonio.oliva@lumigrid.fi`) | South-East Finland | Meter, solar generator, battery |
| Simon Ihrig (`simon.ihrig@lumigrid.fi`) | South-West Finland | Meter |

You can also create a new participant from the sign-in screen.

### Administrators

| Name | Email | Level |
| --- | --- | --- |
| Michele Cocco | `admin1@lumigrid.fi` | Level 1 — analysis |
| Francesco Totti | `admin2@lumigrid.fi` | Level 2 — market operations |
| Michael Jackson | `admin3@lumigrid.fi` | Level 3 — participant management |
| Valentino Rossi | `admin4@lumigrid.fi` | Level 4 — administrator management |
| Roberto Fellini | `admin5@lumigrid.fi` | Level 5 — full privileges |

## Features

### Participants

- view production, consumption, and recent meter readings;
- manage generators, batteries, and meters;
- register devices and update their details;
- view consumption sources and battery status;
- track the monthly wallet, earnings, orders, and completed trades;
- update profile details and email;
- request account deletion and anonymization.

### Administrators

- monitor market activity by region;
- search for users and trades;
- manage users, permissions, and administrator levels;
- enable or suspend participant buying and selling;
- view orders, trades, analytics, and audit logs;
- create and configure administrative actions.

## How it works

1. The simulator generates periodic device readings.
2. Kafka streams readings to the ingestion service.
3. The consumer validates events and stores them in TimescaleDB.
4. The trading engine calculates net positions, generates orders, and matches them within each region.
5. Settlement updates trades, wallets, and ledger entries in a PostgreSQL transaction.
6. The Global, Regional, and Analysis APIs provide data to the SPA.

The browser communicates only with the Global API. Requests are routed internally
to the appropriate Regional or Analysis API.

In DEMO mode, each five seconds advances simulated time by 15 minutes; the dashboard
shows simulated timestamps, which can run ahead of the real clock.

The 7-day Summary groups trades by calendar date, so a rolling seven-day period can
show eight dates.

PostgreSQL standbys stream WAL asynchronously; commits do not wait for them, and
automatic failover is not configured.

The deterministic seed creates 0–4 optional resources per generated participant
(meters are separate); every non-empty installation has a generator. Generators
are 3–10 kW, batteries are 5–15 kWh, and prices remain €0.05–€0.25/kWh. Sources
are solar/wind, weighted 70/30 solar/wind in South-West and South-East Finland
and 30/70 in North Finland. With seed 42, the generated resource counts are:

- South-East: 2/3/4/0/4/4/2/2/1/3
- South-West: 2/3/1/3/2/3/2/0/0/3
- North: 1/3/1/2/4/4/0/3/4/3

The featured participants have fixed optional resource counts of 2/2 in
South-West (Matteo and Simon), 2 in North (Andrea), and 2 in South-East (Antonio);
each also has one mandatory meter.

## Known simplifications

- **Replication:** PostgreSQL streaming replication is asynchronous for all tables. The design asks for synchronous (eager) replication on some tables. The prototype does not configure `synchronous_standby_names`. Justification: prototype scope; analytics reads tolerate seconds of lag; it trades consistency for simplicity and availability in a single-machine demo.
- **Database separation:** the market PostgreSQL per region is a single database, not separate databases for participants, installations/devices and orders/trades. Justification: prototype scope; logical separation is kept at schema/table level.
- **Solar production:** the profile has no seasonal variation or latitude-based adjustment.
- **Wind production:** the profile is generic and smoothed, not driven by local weather.
- **Consumption:** household profiles do not include seasonal heating demand.
- **Batteries:** stored energy is modeled, but charge and discharge power limits are not.

## Tests

Run the unit, API, and seed test suites locally with `pytest`:

```bash
pytest -v tests/test_positions.py tests/test_orders.py tests/test_matching.py \
  tests/test_auth_and_rbac.py tests/test_regional_api.py tests/test_wallet_monthly_reset.py \
  tests/test_analysis_replica_errors.py tests/test_simulator.py tests/seed/
```

Database and Kafka integration tests (`test_settlement.py`, `test_concurrency.py`,
`test_idempotency.py`, `test_integration.py`, `test_global_and_analysis.py`) require
dedicated `lumigrid_test_*` databases and a running Kafka broker; see
[docs/TESTS.md](docs/TESTS.md) for details. Never point tests at demo databases.

## Documentation

- [Architecture and repository layout](docs/ARCHITECTURE.md)
- [Testing guide](docs/TESTS.md)
- [LumiGrid project design document](docs/Group_E++_Design_Document_LumiGrid.pdf)
