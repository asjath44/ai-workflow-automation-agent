FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir fastapi uvicorn

COPY src ./src
COPY api ./api
COPY data ./data
COPY scripts ./scripts

ENV PYTHONPATH=/app/src
EXPOSE 8000

# Serves the FastAPI interface; docs at http://localhost:8000/docs
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
