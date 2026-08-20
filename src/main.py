from fastapi import FastAPI
from fastapi.responses import ORJSONResponse

# Importing the package registers every table model with SQLModel.metadata and
# the SQLAlchemy class registry, which relationship resolution depends on.
import src.models.categories.sqlmodels  # noqa: F401
from src.routers.router import api_router

app = FastAPI(
    title="BeldiAI Backend",
    version="0.1.0",
    default_response_class=ORJSONResponse,
)

app.include_router(api_router)


@app.get("/")
def root():
    return {"message": "BeldiAI Backend is running"}


@app.get("/health")
def health():
    return {"status": "ok"}
