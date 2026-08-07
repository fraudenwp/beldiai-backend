from fastapi import FastAPI

app = FastAPI(
    title="BeldiAI Backend",
    version="0.1.0",
)


@app.get("/")
def root():
    return {"message": "BeldiAI Backend is running"}


@app.get("/health")
def health():
    return {"status": "ok"}
