# ollama.lourie.info — Status Frontend

A small, self-hosted status page for a personal, CPU-only Ollama server.
It shows:

- Whether the Ollama server is reachable.
- The list of models installed on the server.
- Which models are currently loaded in memory (and how much RAM they use).

The page is **read-only** — it does not expose any inference endpoints and
never reveals the API key to the browser.

---

## Architecture
Internet
│
▼
Nginx (ollama.lourie.info, TLS)
│
├── /v1/* → Ollama (existing OpenAI-compatible API, unchanged)
├── /api/* → backend container (Flask + Gunicorn) ← NEW
└── / → frontend container (static HTML/JS) ← NEW

- **backend/** — Flask app that holds `OLLAMA_API_KEY` and proxies requests to
  Ollama's native `/api/tags` and `/api/ps` endpoints.
- **frontend/** — a single `index.html` served by `nginx:alpine`. It calls only
  `/api/models` and `/api/memory` on the same origin, so no CORS is involved.
---

## Repository layout
.
├── app.py                 # Flask backend + status page
├── index.html             # frontend
├── requirements.txt
├── Dockerfile
├── docker-compose.yml     # local testing
├── deploy.sh              # pull latest image + recreate + rollback
├── DEPLOY.md              # GitHub Actions / server / nginx guide
├── nginx/
│ └── ollama.lourie.info.conf
├── .env.example
├── .gitignore
└── .github/
    └── workflows/
        └── docker.yml


---

## Environment variables

The backend reads **one** variable:

| Variable         | Purpose                                   | Example                     |
| ---------------- | ----------------------------------------- | --------------------------- |
| `OLLAMA_API_KEY` | Bearer token expected by the Ollama proxy | `sk-...` (your real secret) |

Optional overrides (with sensible defaults):

| Variable       | Default                     |
| -------------- | --------------------------- |
| `OLLAMA_BASE`  | `http://ollama:8001`        |
| `REQUEST_TIMEOUT` | `10` (seconds)           |
| `PORT`         | `5000`                      |

### Creating the `.env`

Copy the example and fill it in:

```bash
cp .env.example .env
chmod 600 .env
$EDITOR .env

    OLLAMA_API_KEY="your-real-key"
    OLLAMA_BASE="your-ollama-server-URL"
```

For local runs `python-dotenv` strips the quotes. On the production server
`docker --env-file` does **not**, so keep `/opt/ollama-status/.env` without
quotes:

```dotenv
OLLAMA_API_KEY=your-real-key
OLLAMA_BASE=https://ollama.lourie.info
```

Never commit .env. It's already listed in .gitignore. On the production
server keep it at /opt/ollama-status/.env with mode 600 and owned by the
deploy user. See `DEPLOY.md` for deployment and automatic updates.

---

## Local run

```bash
flask --app app run --port 5000
```

`python-dotenv` is installed, so `.env` is loaded automatically. For local
testing the Flask app also serves `index.html` at `/`; in production nginx
serves the static frontend instead.

---

## Tests

The backend tests use only the standard library (`unittest`). They load
`OLLAMA_BASE` and `OLLAMA_API_KEY` from `.env` and make **real** requests to
the configured Ollama server — no API mocking:

```bash
python -m unittest -v test_app.py
```

or, with the project virtualenv:

```bash
venv/bin/python -m unittest -v test_app.py
```

If Ollama is unreachable, the live integration tests are skipped with a
reason; configuration and error-path tests still run. The live request
timeout can be raised with `OLLAMA_TEST_TIMEOUT` (default `10` seconds).
