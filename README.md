# BeldiAI Backend

Async FastAPI + SQLModel + PostgreSQL backend running in Docker. Development uses a local Postgres container; production connects to an external database via `DATABASE_URL`.

Everything from the endpoints down to the database driver is async (`create_async_engine` + `AsyncSession` over psycopg 3).

## Project Structure

```
beldiai-backend/
├── migrations/           # Alembic environment (env.py, helpers.py, versions/)
├── alembic.ini           # Alembic configuration (script_location = migrations)
├── ruff.toml             # Lint rules the project conventions override
├── src/
│   ├── main.py           # FastAPI application
│   ├── database.py       # Async engine, SessionLocal, get_session
│   ├── controllers/      # Endpoints — thin, delegate straight to crud
│   ├── crud/             # Async database operations, one class per table
│   ├── models/
│   │   └── categories/
│   │       ├── sqlmodels/            # table=True models + Base/Create/Update
│   │       └── basemodels/
│   │           ├── for_sqlmodels/    # One response model per table
│   │           └── response/         # API response envelopes
│   ├── routers/          # router.py aggregates controllers under /api
│   ├── constants/        # Enums and shared configuration
│   ├── services/         # External integrations (iyzico etc.) — empty for now
│   └── utils/            # Helpers (uuid7 key generation)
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
- `src/` and `migrations/` are volume-mounted, so code changes apply instantly (hot reload).

Host ports are offset (5433 for Postgres, 5679 for debugpy) so this stack can run alongside other local projects.

## Layers

A request flows straight down; there is no service layer in between:

```
routers/router.py  →  controllers/<entity>.py  →  crud/<entity>.py  →  models/
   (mounts /api)        (endpoints, HTTP)          (async DB calls)
```

- **controllers/** holds the FastAPI endpoints, grouped in a class of
  `@staticmethod`s. Each one stays a one-liner where possible. HTTP concerns
  (404, status codes) live here; every endpoint returns `HTTP_200_OK`.
- **crud/** holds one class per table (`UserCRUD`) of async `@staticmethod`s.
  `db` is always the last argument. Reads return response models, never ORM
  rows, and an empty result is `None`/`[]` rather than a 404.
- **services/** is reserved for external integrations (payment providers such
  as iyzico, mail, SMS). It is intentionally empty for now.
- **models/categories/sqlmodels/** defines the `table=True` models together
  with their `Base`/`Create`/`Update` schemas;
  **models/categories/basemodels/for_sqlmodels/** holds one plain-Pydantic
  response model per table; **basemodels/response/** holds the envelopes an
  endpoint returns (`UsersResponse`, `MessageResponse`).

## Model Conventions

- **Table names come from the class name.** No `__tablename__` anywhere —
  `RequestCategory` is the `requestcategory` table. Names are singular, and
  related tables accordion off a common prefix (`Request`, `RequestFile`,
  `RequestReviewStatusHistory`).
- **Every table carries the same four columns**, inherited from `TableBase`:
  `id`, `created_at`, `updated_at`, `deleted_at`.
- **Primary keys are UUIDv7 strings**, generated in the application by
  `src/utils/identifier.py`. The first 48 bits are a millisecond timestamp, so
  keys are time-ordered: index inserts stay append-only instead of scattering
  across the B-tree, and `ORDER BY id` is a valid creation-order sort. That is
  what `UserCRUD.read_users` pages on. `uuid.uuid7()` is Python 3.14 only, so
  the `uuid-utils` backport supplies it on 3.12.
- **Deletes are soft.** Rows are never removed; `deleted_at` is stamped and
  every read filters `deleted_at IS NULL`. Note that a soft-deleted row still
  occupies its unique indexes — a deleted username cannot be re-registered.
- **Foreign keys and searched columns are indexed**, declared as
  `Field(sa_column=Column(ForeignKey(...), nullable=..., index=True))`.
- **Annotations use the typing module**: `Optional[str]`, not `str | None`;
  `List["Request"]`, not `list["Request"]`.
- **Relationships default to `lazy="noload"`** and are loaded explicitly with
  `selectinload()`. Only relations needed by more than half of the reads —
  a request's type, category and department — use `lazy="selectin"`.

The `User` model uses `CITEXT` for `username` and `email`, so uniqueness and
lookups are case-insensitive (`TestUser` and `testuser` collide). The initial
migration enables the `citext` extension.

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

The script directory is `migrations/`, not the Alembic default `alembic/`, so
that revisions can `from migrations.helpers import ...` — the package has to be
importable, and `alembic` already names the installed library.

Migration commands run inside the dev container. Models live under
`src/models/categories/sqlmodels/`; `migrations/env.py` imports that package as
a whole (which is also what registers relationships) and targets
`SQLModel.metadata`, so autogenerate sees every table without a per-model
import line.

```bash
# Generate a new migration from model changes
docker compose -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "add petition table"

# Apply migrations (upgrade to latest)
docker compose -f docker-compose.dev.yml exec backend alembic upgrade head

# Roll back one revision
docker compose -f docker-compose.dev.yml exec backend alembic downgrade -1

# Roll back everything (empty schema)
docker compose -f docker-compose.dev.yml exec backend alembic downgrade base

# Show current revision and history
docker compose -f docker-compose.dev.yml exec backend alembic current
docker compose -f docker-compose.dev.yml exec backend alembic history

# Fail if the models have drifted from the migrations
docker compose -f docker-compose.dev.yml exec backend alembic check
```

If the stack is not running, use `run --rm backend` instead of `exec backend`
for one-off commands.

Generated migration files land in `migrations/versions/` (visible on the host
thanks to the volume mount). Always review autogenerate output before
committing, and in particular:

### Indexes must be built CONCURRENTLY

A plain `CREATE INDEX` holds a lock that blocks writes to the table for the
whole build, and scans the table while holding it. On a large, busy table that
stalls request handlers for the length of the deploy. Autogenerate always emits
the plain form, so every `op.create_index` / `op.drop_index` in a generated
revision has to be swapped for the wrappers in `migrations/helpers.py`:

```python
from migrations.helpers import create_index_concurrently, drop_index_concurrently

def upgrade() -> None:
    create_index_concurrently("ix_foo_bar", "foo", ["bar"])

def downgrade() -> None:
    drop_index_concurrently("ix_foo_bar", table_name="foo")
```

Two consequences worth knowing:

- Each call runs inside `autocommit_block()`, which commits whatever the
  revision has done so far. Put index work at the **end** of a revision, after
  the tables it indexes exist.
- A concurrent build that fails leaves an **invalid** index behind that still
  counts as existing, so the wrapper's `if_not_exists` will skip the rebuild.
  Drop the invalid index by hand before re-running.

Autogenerated revisions also need a formatting pass before they are committed:

```bash
ruff check --fix migrations/versions && ruff format migrations/versions
```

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

## Linting and Formatting

Ruff is both the linter and the formatter.

```bash
ruff check src migrations          # lint
ruff check --fix src migrations    # lint with safe autofixes
ruff format src migrations         # format
```

`ruff.toml` turns off the default rules that contradict conventions the
project requires:

- `C408` — `sa_relationship_kwargs=dict(...)` is the mandated relationship form.
- `B008` — `Depends()` in a default argument is how FastAPI declares a dependency.
- `DTZ005` — the required `created_at`/`updated_at` columns are naive `datetime.now()`.
- `UP006`, `UP007`, `UP035`, `UP045` — annotations use the typing module
  (`Optional[str]`, `List[X]`, `Union[...]`, `Sequence[...]`), not the PEP
  585/604 builtins. Each of these rules rewrites one of those back to
  `str | None` or `list[X]`.

Generated migrations additionally ignore `F401`, since the revision template
imports the full toolkit up front.
