# LumiGrid frontend

The frontend is a vanilla JavaScript SPA served by the Global API at
http://localhost:8000. It communicates only with the Global API; no separate
frontend container or port is required.

## Run locally

From the repository root, start the stack as described in the main README:

```bash
docker compose up -d --build global-api regional-api analysis-api reading-consumer meter-simulator trading-engine
```

Open http://localhost:8000. The sign-in screen includes demo accounts.

## API usage

The browser-side API client is in `js/api.js`. It calls the Global API for login,
profile, participant dashboard, summary and device operations, and administrator
views. Requests use the authenticated JWT; the frontend does not send a user ID
or region.

The SPA does not use Streamlit or a separate `USE_MOCK` mode.
