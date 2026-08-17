# BeldiAI Backend

Async FastAPI + SQLModel + PostgreSQL backend running in Docker. Development uses a local Postgres container; production connects to an external database via `DATABASE_URL`.

Everything from the endpoints down to the database driver is async (`create_async_engine` + `AsyncSession` over psycopg 3).

## Project Structure

```
beldiai-backend/
├── alembic/              # Migration environment (env.py, versions/)
├── alembic.ini           # Alembic configuration
├── src/
│   ├── main.py           # FastAPI application
│   ├── database.py       # Async engine, SessionLocal, get_db
│   ├── controller/       # Endpoints — thin, delegate straight to crud
│   ├── crud/             # Async database functions
│   ├── models/
│   │   ├── sqlmodels/    # SQLModel table models (table=True)
│   │   └── basemodels/   # SQLModel schemas (request/response)
│   ├── routers/          # router.py aggregates controllers under /api
│   └── services/         # External integrations (iyzico etc.) — empty for now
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
- Dev Postgres: `localhost:5433` (5432 inside the container), user/password/db: `beldi`/`beldi`/`beldi`
- `src/` and `alembic/` are volume-mounted, so code changes apply instantly (hot reload).

Host ports are offset (5433 for Postgres, 5679 for debugpy) so this stack can run alongside other local projects.

## Layers

A request flows straight down; there is no service layer in between:

```
routers/router.py  →  controller/<entity>.py  →  crud/<entity>.py  →  models/
   (mounts /api)        (endpoints, HTTP)         (async DB calls)
```

- **controller/** holds the FastAPI endpoints. Each one stays a one-liner where possible: `return await user_crud.get_multiple(db, ...)`. HTTP concerns (404, 409, status codes) live here.
- **crud/** holds the async database functions: `get`, `get_multiple`, `get_by_username`, `get_by_email`, `create`, `update`, `delete`.
- **services/** is reserved for external integrations (payment providers such as iyzico, mail, SMS). It is intentionally empty for now.
- **models/basemodels/** defines the non-table SQLModel schemas (`UserBase`, `UserCreate`, `UserUpdate`, `UserRead`); **models/sqlmodels/** defines the `table=True` models.

The example `User` model uses `CITEXT` for `username` and `email`, so uniqueness and lookups are case-insensitive (`TestUser` and `testuser` collide). The initial migration enables the `citext` extension.

## Debugging (debugpy)

The dev container starts under debugpy with `--wait-for-client`: **the server does not start until a debugger attaches** on host port 5679 (5678 inside the container).

1. Start the dev stack: `docker compose -f docker-compose.dev.yml up -d`
2. In VS Code, press F5 with the **Attach to BeldiAI Backend (Docker)** configuration. It ships with the repo in `.vscode/launch.json` and assumes this folder is the opened workspace. Once attached, uvicorn boots and the API becomes reachable.
3. Set breakpoints in `src/` — path mappings translate `/app` in the container to the repo root on the host.

Notes:

- The API stays unreachable (connection refused on :8000) until you attach — this is intentional.
- **Hot reload is off while debugging.** `uvicorn --reload` runs the app in a child process that inherits `--wait-for-client`, so the child waits for a debugger client that never arrives and the API never starts serving. The symptom is an attach that hangs on "loading" forever. Restart the container to pick up code changes.
- debugpy accepts a single client. If an attach fails or is cancelled, restart the container before trying again: `docker compose -f docker-compose.dev.yml restart backend`.
- To run with hot reload and no debugger, override the command:
  `docker compose -f docker-compose.dev.yml run --rm --service-ports backend uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload`

## Production

Copy `.env.example` to `.env` and set the external database URL:

```bash
cp .env.example .env
# In .env: DATABASE_URL=postgresql+psycopg://user:password@db-host:5432/dbname
docker compose up -d --build
```

## Migrations (Alembic)

Migration commands run inside the dev container. Models live under `src/models/sqlmodels/` and must be imported in `alembic/env.py` so autogenerate can detect them — `env.py` targets `SQLModel.metadata` and runs migrations over the async engine.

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

- `requirements.in` → prod dependencies (fastapi, sqlmodel, sqlalchemy[asyncio], psycopg, alembic...)
- `requirements.dev.in` → dev tools on top of prod (pytest, httpx, ruff, debugpy)
- The dev image installs `requirements.dev.txt`, the prod image installs `requirements.txt` (Dockerfile `REQUIREMENTS` build arg).
