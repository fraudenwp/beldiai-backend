# BeldiAI Backend

FastAPI + SQLAlchemy + PostgreSQL backend running in Docker. Development uses a local Postgres container; production connects to an external database via `DATABASE_URL`.

## Project Structure

```
beldiai-backend/
├── alembic/              # Migration environment (env.py, versions/)
├── alembic.ini           # Alembic configuration
├── src/
│   ├── main.py           # FastAPI application
│   ├── database.py       # Engine, SessionLocal, Base, get_db
│   ├── controller/       # Controller layer
│   ├── crud/             # DB read/write operations
│   ├── models/
│   │   ├── sqlmodels/    # SQLAlchemy ORM models (tables)
│   │   └── basemodels/   # Pydantic schemas (request/response)
│   ├── routers/          # API endpoint definitions
│   └── services/         # Service layer
├── Dockerfile
├── docker-compose.yml     # Prod: connects to external DB via DATABASE_URL
├── docker-compose.dev.yml # Dev: Postgres container + hot reload
├── requirements.in        # Prod dependencies (source)
├── requirements.dev.in    # Dev dependencies (source)
├── requirements.txt       # Compiled lock file (pip-compile output)
└── requirements.dev.txt   # Compiled dev lock file
```

## Running the Dev Environment

```bash
# First run, or whenever dependencies change
docker compose -f docker-compose.dev.yml up --build -d

# Normal startup (detached)
docker compose -f docker-compose.dev.yml up -d

# Follow logs
docker compose -f docker-compose.dev.yml logs -f backend

# Stop (pgdata volume is preserved)
docker compose -f docker-compose.dev.yml down

# Stop and delete database data
docker compose -f docker-compose.dev.yml down -v
```

- API: http://localhost:8000
- Swagger UI: http://localhost:8000/docs
- Dev Postgres: `localhost:5432`, user/password/db: `beldi`/`beldi`/`beldi`
- `src/` and `alembic/` are volume-mounted, so code changes apply instantly (hot reload).

## Debugging (debugpy)

The dev container starts under debugpy with `--wait-for-client`: **the server does not start until a debugger attaches** on port 5678.

1. Start the dev stack: `docker compose -f docker-compose.dev.yml up -d`
2. In VS Code, press F5 with the **Attach to BeldiAI Backend (Docker)** configuration (defined in `.vscode/launch.json` at the workspace root). Once attached, uvicorn boots and the API becomes reachable.
3. Set breakpoints in `src/` — path mappings translate `/app` in the container to `beldiai-backend/` on the host.

Notes:

- The API stays unreachable (connection refused on :8000) until you attach — this is intentional.
- Hot reload still works while attached; if breakpoints stop binding after a reload, detach and re-attach (F5).
- To run without the debugger temporarily, override the command:
  `docker compose -f docker-compose.dev.yml run --rm --service-ports backend uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload`

## Production

Copy `.env.example` to `.env` and set the external database URL:

```bash
cp .env.example .env
# In .env: DATABASE_URL=postgresql+psycopg://user:password@db-host:5432/dbname
docker compose up -d --build
```

## Migrations (Alembic)

Migration commands run inside the dev container. Models live under `src/models/sqlmodels/` and must be imported in `alembic/env.py` so autogenerate can detect them.

```bash
# Generate a new migration from model changes
docker compose -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "create user table"

# Apply migrations (upgrade to latest)
docker compose -f docker-compose.dev.yml exec backend alembic upgrade head

# Roll back one revision
docker compose -f docker-compose.dev.yml exec backend alembic downgrade -1

# Roll back everything (empty schema)
docker compose -f docker-compose.dev.yml exec backend alembic downgrade base

# Show current revision and history
docker compose -f docker-compose.dev.yml exec backend alembic current
docker compose -f docker-compose.dev.yml exec backend alembic history
```

If the stack is not running, use `run --rm backend` instead of `exec backend` for one-off commands.

Generated migration files land in `alembic/versions/` (visible on the host thanks to the volume mount). Always review autogenerate output before committing.

Applying migrations in production:

```bash
docker compose exec backend alembic upgrade head
```

## Dependency Management (pip-tools)

`.in` files are the hand-written source; `.txt` lock files are compiled from them with `pip-compile`. Never edit `.txt` files by hand.

```bash
# Add a package: write it to requirements.in (or requirements.dev.in), then compile
pip-compile --strip-extras requirements.in -o requirements.txt
pip-compile --strip-extras requirements.dev.in -o requirements.dev.txt

# Rebuild the image after compiling
docker compose -f docker-compose.dev.yml up -d --build
```

- `requirements.in` → prod dependencies (fastapi, sqlalchemy, psycopg, alembic...)
- `requirements.dev.in` → dev tools on top of prod (pytest, httpx, ruff)
- The dev image installs `requirements.dev.txt`, the prod image installs `requirements.txt` (Dockerfile `REQUIREMENTS` build arg).
