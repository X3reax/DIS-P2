# LumiGrid — Distributed Electricity Trading Engine & Mockup Platform

**LumiGrid** is a full-stack distributed electricity trading mockup built with **FastAPI**, **SQLAlchemy**, **Alembic**, **PostgreSQL**, **TimescaleDB**, **Apache Kafka**, and a **vanilla ES6/SVG Frontend SPA**, orchestrated strictly with **Docker Compose**.

> **Prototype disclaimer:** This repository is a local demonstration and architectural mockup. It is not deployed in production and is not intended for a regulated live electricity marketplace.

---

## Quick Start (Docker Compose)

1. **Create your environment file:**
   ```bash
   cp .env.example .env
   ```

2. **Start the single-region full stack (Global API + Web UI on `http://localhost:8000`, Regional API on `:8001`, Analysis API on `:8004`):**
   ```bash
   docker compose up -d --build global-api regional-api analysis-api reading-consumer meter-simulator trading-engine
   ```

3. **Or start the 3-region isolated deployment (`SOUTH_WEST_FINLAND`, `NORTH_FINLAND`, `SOUTH_EAST_FINLAND`):**
   ```bash
   ./scripts/start-multiregion.sh
   ```
   The script runs `docker compose -f compose.multiregion.yaml up -d --build` and prints the platform link (**http://localhost:8000**) in the terminal when the command succeeds. Open it in your browser, select a demo account on the sign-in screen to autofill its credentials, then press **Sign in**.

4. **Run the automated test suite in Docker:**
   ```bash
   docker compose up --force-recreate test
   ```
   *(Integration tests reset and clean database tables. To resume the live demo afterward, re-seed with `docker compose up init-db`.)*

5. **Reset the environment:**
   ```bash
   docker compose down -v
   ```

---

## Demo Credentials

- **Market Participants** (single region; password `password123`):
  - `johannes.virtanen@lumigrid.fi` (South-West Finland, Consumer)
  - `olavi.makinen@lumigrid.fi` (North Finland)
  - `juhani.korhonen@lumigrid.fi` (South-East Finland)

- **Market Participants** (multi-region; password `password123`):
  - Johannes Virtanen (South-West Finland): `johannes.virtanen@lumigrid.fi`
  - Olavi Mäkinen (North Finland): `olavi.makinen@lumigrid.fi`
  - Juhani Korhonen (South-East Finland): `juhani.korhonen@lumigrid.fi`

- **Administrators**:
  - `admin1@lumigrid.fi` / `password123` (Level 1 — analysis)
  - `admin2@lumigrid.fi` / `password123` (Level 2 — trade-level actions privileges)
  - `admin3@lumigrid.fi` / `password123` (Level 3 — participant-level actions privileges)
  - `admin4@lumigrid.fi` / `password123` (Level 4 — admin-level actions privileges)
  - `admin5@lumigrid.fi` / `password123` (Level 5 — full privileges)

For simplicity, admin ID is the same as the level of administration.

---

Project documentation is in [`docs/`](docs/):
[architecture and implementation gaps](docs/ARCHITECTURE.md),
[test guide](docs/TESTS.md), and the
[Group E++ design document](docs/Group_E++_Design_Document_LumiGrid.pdf).
