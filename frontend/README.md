# Shared GPU Broker frontend

The React, TypeScript, and Vite dashboard lets users submit and monitor jobs,
inspect nodes, advance simulated time, and review costs. For backend setup and
API details, see the [backend README](../backend/README.md). The
[project README](../README.md) has the full application overview.

## Run locally

Start the backend from the repository root in one terminal:

```bash
source .venv/bin/activate
uvicorn app.main:app --app-dir backend --reload
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL printed in the terminal (normally
`http://localhost:5173`). The dev server proxies `/api` requests to
`http://127.0.0.1:8000` and removes the `/api` prefix.

To start the backend and production frontend together in containers, run
`docker compose up --build` from the repository root. See the
[backend README](../backend/README.md) for container URLs and shutdown details.
The dashboard is available at `http://localhost:8080`; API docs are at
`http://localhost:8080/api/docs`.

To customize the API connection, copy `.env.example` to `.env.local` and set
any of:

```bash
cp .env.example .env.local
```

- `VITE_API_BASE_URL` (defaults to `/api`)
- `VITE_API_PROXY_TARGET` (defaults to `http://127.0.0.1:8000`)
- `VITE_API_DOCS_URL` (defaults to `http://127.0.0.1:8000/docs`)

For a separately hosted frontend and API, use a same-origin reverse proxy or
configure explicit allowed origins in FastAPI.

## Checks

Run from the `frontend/` directory:

```bash
npm run build
npm run lint
```
