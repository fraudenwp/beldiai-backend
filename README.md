# BeldiAI Backend

Backend for a municipal complaint and smart-petition system: citizens file
complaints, requests and suggestions, which are classified, prioritised, routed
to the responsible department and turned into formal petitions. Citizens follow
their case with a tracking code, without needing an account.

Async FastAPI + SQLModel + PostgreSQL, with Taskiq over Redis for background
work, all running in Docker. Development uses a local Postgres container;
production connects to an external database via `DATABASE_URL`.

Everything from the endpoints down to the database driver is async (`create_async_engine` + `AsyncSession` over psycopg 3).

The frontend lives in a separate repository: [beldiai-frontend](https://github.com/fraudenwp/beldiai-frontend).

## Team

Built at **Etkin.ai** as an internship project.

Led by **Ömer Yahya Diri** ([@fraudenwp](https://github.com/fraudenwp)) — project
direction, architecture, the conventions this codebase follows, task breakdown
and code review.

Interns:

| | |
|---|---|
| **Ozan Anar** | [@ozananr](https://github.com/ozananr) |
| **Harun Yahya Aydın** | [@Harun-Yahya-Aydin](https://github.com/Harun-Yahya-Aydin) |
| **Recep Koca** | [@rcpkca34](https://github.com/rcpkca34) |
| **İbrahim Yılmaz** | [@ibrahimyilmaz24](https://github.com/ibrahimyilmaz24) |

## What it does

- **Requests.** Citizens file complaints, requests and suggestions, attach photos
  or videos, and follow them with a tracking code.
- **Classification.** A new request first goes through a spam check, then a
  TF-IDF classifier. If that one is not sure, a language model is asked (Anthropic
  API), and if the category is still unclear an operator decides. Every attempt is saved.
- **Priority.** Scored from the category's usual priority and the urgency of the text.
- **Incidents.** Operators can link requests about the same problem.
- **SLA.** Deadlines per policy, a daily check for violations, and reports.
- **Petitions.** A request can be turned into a formal petition that staff can edit.
- **Notifications** by e-mail when a request is created, assigned or changes status.

Without an `ANTHROPIC_API_KEY`, requests the TF-IDF classifier cannot place go
straight to an operator.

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
│   ├── routers/          # router.py aggregates every controller
│   ├── tasks/            # Taskiq brokers, scheduler and background tasks
│   ├── constants/        # Enums and shared configuration (env.py)
│   ├── services/         # Classification, priority, incidents, SLA, e-mail
│   └── utils/            # Helpers (uuid7 keys, passwords, tokens, tracking codes)
├── data/                 # Categories, departments and labelled example requests
├── scripts/              # First administrator, seeding, classifier evaluation
├── tests/                # pytest suite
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
docker compose -f docker-compose.dev.yml logs -f web

# Stop (pgdata volume is preserved)
docker compose -f docker-compose.dev.yml down

# Stop and delete database data
docker compose -f docker-compose.dev.yml down -v
```

Services: **web** (API), **worker** (background tasks), **scheduler** (cron),
**db** (Postgres), **redis** (task broker), **mailpit** (catches outgoing mail).

- API: http://localhost:8000
- Swagger UI: http://localhost:8000/docs
- Dev Postgres: `localhost:5433` (5432 inside the container), user/password/db: `beldi`/`beldi`/`beldi`
- Dev Redis: `localhost:6380` (6379 inside the container)
- debugpy: 5679 (web), 6910 (worker/broker), 6911 (scheduler), 6912 (worker/broker_schedule)
- `src/` and `migrations/` are volume-mounted, so code changes apply instantly (hot reload).

Host ports are offset (5433 for Postgres, 6380 for Redis, 5679/6910-6912 for debugpy) so this stack can run alongside other local projects.

### First run

Attach a debugger first (see [Debugging](#debugging-debugpy)), or the API will
not answer. Then create the tables, seed the categories and departments, and
add the first administrator:

```bash
docker compose -f docker-compose.dev.yml exec web alembic upgrade head
docker compose -f docker-compose.dev.yml exec web python -m scripts.seed_categories_and_departments
docker compose -f docker-compose.dev.yml exec web python -m scripts.create_administrator \
  --email admin@example.com --first-name Ada --last-name Yilmaz
```

The last command asks for a password. Outgoing mail is caught by Mailpit in
development (http://localhost:8025), so nothing is really sent.

## Layers

Plain reads and writes flow straight down:

```
routers/router.py  →  controllers/<entity>.py  →  crud/<entity>.py  →  models/
  (mounts routers)      (endpoints, HTTP)          (async DB calls)
```

- **controllers/** holds the FastAPI endpoints, grouped in a class of
  `@staticmethod`s. Each one stays a one-liner where possible. HTTP concerns
  (404, status codes) live here; every endpoint returns `HTTP_200_OK`.
- **crud/** holds one class per table (`UserCRUD`) of async `@staticmethod`s.
  `db` is always the last argument. Reads return response models, never ORM
  rows, and an empty result is `None`/`[]` rather than a 404.
- **services/** holds the logic that is more than database access:
  classification, priority scoring, linking incidents, SLA calculation and
  sending e-mail. Controllers, crud and tasks call into it where they need it.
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

### Worker and scheduler

Both also run under debugpy, on their own ports:

| Configuration | Port | Debugs |
|---|---|---|
| **Taskiq: Remote Attach** | 6910 | Tasks the API dispatches (`broker`) |
| **Scheduler: Remote Attach** | 6911 | Dispatch decisions, not task bodies |
| **Scheduler Tasks: Remote Attach** | 6912 | Cron runs (`broker_schedule`) |

**Debug All** is a compound that starts every configuration at once.

Inside the containers the ports are 6900 (tasks), 6901 (scheduler) and 6902
(scheduled tasks). The host side is offset by 10 so another local project can
use the same numbers.

Like web, all of them `--wait-for-client`: **nothing is consumed until a
debugger attaches.** Use the **Debug All** compound — attaching to only some of
them leaves the rest blocked, and a blocked worker looks exactly like an idle
one, so a task you dispatch just sits in Redis.

Two things about worker breakpoints:

- taskiq runs tasks in a **forked child process**, not the process debugpy is
  attached to. VS Code follows the fork by itself (`subProcess` defaults to
  true) and opens a second session for the child — that child session is where
  a breakpoint inside a task body actually hits, and with `--wait-for-client`
  it is also what unblocks the consumer. Seeing two entries per worker in the
  CALL STACK panel is expected, and the queue stays untouched until the second
  one appears.
- Breakpoints in the **scheduler** fire when a schedule comes due, not when the
  task body runs. For the body, attach to a worker.

To run the stack without attaching anything, override the commands:

```bash
docker compose -f docker-compose.dev.yml run --rm --service-ports web \
  uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload

docker compose -f docker-compose.dev.yml run --rm --no-deps worker sh -c "\
  taskiq worker src.tasks.taskiq_setup:broker_schedule --workers 1 & \
  taskiq worker src.tasks.taskiq_setup:broker --workers 1 & wait"

docker compose -f docker-compose.dev.yml run --rm --no-deps scheduler \
  taskiq scheduler src.tasks.taskiq_setup:scheduler --update-interval 5
```

Trigger a task by hand without waiting for a cron. Both need an administrator's
access token:

```bash
curl -X POST -H "Authorization: Bearer <token>" localhost:8000/request/notify/<request_id>   # broker
curl -X POST -H "Authorization: Bearer <token>" localhost:8000/request/open_summary/         # broker_schedule
```

Notes:

- The API stays unreachable (connection refused on :8000) until you attach — this is intentional.
- **Hot reload is off while debugging.** `uvicorn --reload` runs the app in a child process that inherits `--wait-for-client`, so the child waits for a debugger client that never arrives and the API never starts serving. The symptom is an attach that hangs on "loading" forever. Restart the container to pick up code changes.
- debugpy accepts a single client. If an attach fails or is cancelled, restart the container before trying again: `docker compose -f docker-compose.dev.yml restart web`.
- To run with hot reload and no debugger, override the command:
  `docker compose -f docker-compose.dev.yml run --rm --service-ports web uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload`

## Production

Copy `.env.example` to `.env`, then set the external database URL, a long random
`JWT_SECRET_KEY` and the SMTP settings:

```bash
cp .env.example .env
# In .env: ENV=production
#          DATABASE_URL=postgresql+psycopg://user:password@db-host:5432/dbname
#          JWT_SECRET_KEY=<long random value>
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
docker compose -f docker-compose.dev.yml exec web alembic revision --autogenerate -m "add petition table"

# Apply migrations (upgrade to latest)
docker compose -f docker-compose.dev.yml exec web alembic upgrade head

# Roll back one revision
docker compose -f docker-compose.dev.yml exec web alembic downgrade -1

# Roll back everything (empty schema)
docker compose -f docker-compose.dev.yml exec web alembic downgrade base

# Show current revision and history
docker compose -f docker-compose.dev.yml exec web alembic current
docker compose -f docker-compose.dev.yml exec web alembic history

# Fail if the models have drifted from the migrations
docker compose -f docker-compose.dev.yml exec web alembic check
```

If the stack is not running, use `run --rm web` instead of `exec web`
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
docker compose exec web alembic upgrade head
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

## Background Tasks (Taskiq)

Redis-backed. Three processes share one image, told apart by the `COMMAND`
environment variable:

| Service | Role |
|---|---|
| `web` | Produces tasks. Never consumes — the broker starts in the FastAPI lifespan only when `is_worker_process` is false. |
| `worker` | Consumes. Runs **two** taskiq workers, one per stream (see below). |
| `scheduler` | Dispatches cron runs and retry backoff. Must stay a singleton. |

### Two brokers, one Redis

`src/tasks/taskiq_setup.py` builds two stream brokers over separate Redis
databases:

- **`broker`** — work the API dispatches.
- **`broker_schedule`** — cron tasks. Kept on its own stream so a backlog of
  scheduled work cannot starve live requests.

Both are consumed by the `worker` container, which is why its command starts
two taskiq processes. Consuming only `broker` would leave every scheduled task
sitting in Redis forever.

`RedisStreamBroker` has no delayed delivery of its own, so retry backoff is
realised by writing the retry to a schedule source and letting the scheduler
dispatch it at the target time — which is why `scheduler` is required even if
you never write a cron task.

The scheduler sends every message through `RoutingBroker`, which delivers it to
whichever broker the task is registered on: a cron run to `broker_schedule`, a
retry of an API task back to `broker`. Sending everything to `broker_schedule`,
as this setup first did, handed retries of `broker` tasks to a consumer that
could not run them — they were logged as `task ... is not found` and dropped,
so no `RETRYABLE` task was ever actually retried.

The scheduler also runs with `--update-interval 5`. By default it re-reads its
schedule sources once a minute, so a retry scheduled one second out would sit
for up to sixty.

### Writing a task

```python
from src.tasks.taskiq_setup import broker
from src.tasks.defaults import RETRYABLE


@broker.task()  # not retried on failure
async def send_something_task(request_id: str) -> None: ...


@broker.task(**RETRYABLE)  # retried with backoff: 3 attempts in total
async def recompute_something_task(request_id: str) -> None: ...
```

Enqueue with `await send_something_task.kiq(request_id)`.

`max_retries` counts every attempt, the first included: SmartRetryMiddleware
retries only while the attempt number is below it, so `RETRYABLE`'s 3 means
one run plus two retries.

**Retry is opt-in.** `SmartRetryMiddleware` runs with `default_retry_label=False`,
so a task is retried only when it says so. Most tasks here end in a
side-effect a citizen can observe — an SMS, an e-mail, a new row — where a
blind retry duplicates it. Mark a task `RETRYABLE` only when it is idempotent
or guards against duplicates. See `src/tasks/defaults.py`.

For a session, depend on `get_task_session`:

```python
from taskiq import TaskiqDepends
from src.database import get_task_session


async def my_task(db: AsyncSession = TaskiqDepends(get_task_session)) -> None: ...
```

### Registering a new task module

Add an import line to `_register_tasks()` at the bottom of
`src/tasks/taskiq_setup.py`. taskiq's `--fs-discover` only globs `**/tasks.py`,
which matches nothing in this layout, so registration is explicit — the same
shape `src/models/categories/sqlmodels/__init__.py` uses for models. Forget it
and the worker rejects the message with `task ... is not found`.

### Cron

```python
from src.tasks.taskiq_setup import broker_schedule

@broker_schedule.task(schedule=[{"cron": "0 8 * * *"}], **RETRYABLE)
async def cron_something(...) -> None: ...
```

Cron tasks go on `broker_schedule`, not `broker`.

```bash
# Follow worker output
docker compose -f docker-compose.dev.yml logs -f worker

# Follow scheduler output
docker compose -f docker-compose.dev.yml logs -f scheduler
```

## Tests

The tests use their own database, `beldi_test`. Create it once, then run them:

```bash
docker compose -f docker-compose.dev.yml exec db createdb -U beldi beldi_test
docker compose -f docker-compose.dev.yml exec web pytest
```

Each test runs in a transaction that is rolled back at the end. Set
`TEST_DATABASE_URL` to use another database.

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
