from fastapi import FastAPI

from src.routers.router import api_router

app = FastAPI(
    title="BeldiAI Backend",
    version="0.1.0",
)

app.include_router(api_router)


@app.get("/")
def root():
    return {"message": "BeldiAI Backend is running"}


@app.get("/health")
def health():
    return {"status": "ok"}
