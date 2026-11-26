# LumiGrid — Distributed Electricity Trading Engine & Mockup Platform

**LumiGrid** is a full-stack distributed electricity trading mockup built with **FastAPI**, **SQLAlchemy**, **Alembic**, **PostgreSQL**, **TimescaleDB**, **Apache Kafka**, and a **vanilla ES6/SVG Frontend SPA**, orchestrated strictly with **Docker Compose**.

> **Prototype disclaimer:** This repository is a local demonstration and architectural mockup. It is not deployed in production and is not intended for a regulated live electricity marketplace.

---

## Quick Start (Docker Compose)

1. **Create your environment file:**
   ```bash
   cp .env.example .env
   ```

2. **Local Development: Add backend root**
   When running Python scripts directly from the project root, configure PYTHONPATH so Python can resolve the lumigrid package.

   Windows (PowerShell):
   ```powershell
      $env:PYTHONPATH = "$PWD\backend"
   ```

   Linux / macOS:
   ```linux
      export PYTHONPATH="$PWD/backend"
   ```

   This configuration applies to the current terminal session. It must be set again when opening a new terminal.

3. **Start the single-region full stack (Global API + Web UI on `http://localhost:8000`, Regional API on `:8001`, Analysis API on `:8004`):**
   ```bash
   docker compose up -d --build global-api regional-api analysis-api reading-consumer meter-simulator trading-engine
   ```

4. **Or start the 3-region isolated deployment (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND`):**
   ```bash
   docker compose -f compose.multiregion.yaml up -d --build
   ```
   Open **http://localhost:8000** in your browser. The Sign-in screen includes one-click **Quick Demo Accounts** for Market Participants across regions and Administrators at levels 1, 2, and 5.

5. **Run the automated test suite in Docker:**
   ```bash
   docker compose up --force-recreate test
   ```
   *(Integration tests reset and clean database tables. To resume the live demo afterward, re-seed with `docker compose up init-db`.)*

6. **Reset the environment:**
   ```bash
   docker compose down -v
   ```

---

## Demo Credentials

- **Market Participants** (password `password123`):
  - `alex.rivera@lumigrid.fi` (South-West Finland, Solar Prosumer)
  - `elena.nieminen@lumigrid.fi` (South-West Finland, Battery Prosumer)
  - `laura.virtanen@lumigrid.fi` (South-West Finland, Consumer)
  - `olli.makinen@lumigrid.fi` (North Finland, Wind Prosumer)
  - `jukka.heikkinen@lumigrid.fi` (South-East Finland, Solar Prosumer)
- **Administrators**:
  - `sam.taylor@lumigrid.fi` / `admin123` (Level 5 — full privileges)
  - `operator@lumigrid.fi` / `operator123` (Level 2 — toggle participant buy/sell flags)
  - `analyst@lumigrid.fi` / `analyst123` (Level 1 — read-only supervision & analysis)

Project documentation is in [`docs/`](docs/):
[architecture and implementation gaps](docs/ARCHITECTURE.md),
[test guide](docs/TESTS.md), and the
[Group E++ design document](docs/Group_E++_Design_Document_LumiGrid.pdf).
