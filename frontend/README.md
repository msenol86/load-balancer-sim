# Frontend

A small React (Vite) dashboard for the load balancer simulation:

- **Servers:** list, add, edit, delete, and reset to the default servers.
- **Simulation:** choose a strategy and the optional limits, run it, see the summary, download `run.jsonl`.

## Run locally

Start the backend first (from the project root):

```
python -m uvicorn api.main:app --reload
```

Then, in this folder:

```
npm install
npm run dev
```

Open http://localhost:5173. The Vite dev server forwards every `/api/...` request to the backend on
port 8000 (see `vite.config.js`), so no CORS setup is needed.
