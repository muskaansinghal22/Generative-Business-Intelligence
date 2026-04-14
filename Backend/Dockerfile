FROM node:20-alpine AS frontend-builder

WORKDIR /frontend

COPY Frontend/package*.json ./

RUN npm install

COPY Frontend/ ./

RUN npm run build

# Backend stage
FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    python3-dev \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY Backend/requirements.txt ./

RUN uv pip install --system --no-cache -r requirements.txt

COPY Backend/ .

# Copy frontend build from frontend-builder stage
COPY --from=frontend-builder /frontend/dist /app/static

ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uv", "run", "main.py"]