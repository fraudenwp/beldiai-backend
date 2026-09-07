from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

# Importing the package registers every table model with SQLModel.metadata and
# the SQLAlchemy class registry, which relationship resolution depends on.
import src.models.categories.sqlmodels  # noqa: F401
from src.constants.env import CORS_ALLOW_ORIGINS, MAX_REQUEST_BODY_BYTES
from src.routers.router import api_router
from src.tasks.taskiq_setup import broker
from src.utils.body_size_limit import MaxBodySizeMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Connect the broker so endpoints can enqueue work.

    The web process only ever produces tasks, never consumes them: without
    is_worker_process the broker would also try to start a consumer here and
    compete with the worker container for messages.
    """
    if not broker.is_worker_process:
        await broker.startup()
    yield
    if not broker.is_worker_process:
        await broker.shutdown()


app = FastAPI(
    title="BeldiAI Backend",
    version="0.1.0",
    default_response_class=ORJSONResponse,
    lifespan=lifespan,
)

# Outermost: a body over the cap is refused before CORS, routing or the
# multipart parser ever touch it, so oversized uploads cost nothing to
# reject. Added last because Starlette applies middleware bottom-up.
app.add_middleware(MaxBodySizeMiddleware, max_body_size=MAX_REQUEST_BODY_BYTES)

# Origins come from the environment: a hardcoded localhost would leave
# production unable to talk to its own frontend. allow_credentials stays off
# because the browser sends the token in the Authorization header, not a
# cookie -- turning it on would also forbid the "*" wildcards below.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/")
def root():
    return {"message": "BeldiAI Backend is running"}


@app.get("/health")
def health():
    return {"status": "ok"}
