FROM python:3.12-slim

WORKDIR /app

# Install dependencies first to leverage Docker layer caching.
# REQUIREMENTS is overridden to requirements.dev.txt in docker-compose.dev.yml.
ARG REQUIREMENTS=requirements.txt
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

COPY alembic.ini .
COPY migrations ./migrations
COPY src ./src
COPY data ./data
COPY scripts ./scripts

EXPOSE 8000

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
