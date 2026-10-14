# Production image: the FastAPI backend, serving the built frontend on the
# same origin. Built and run by deploy/docker-compose.yml.

FROM node:20-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Baked into the JS bundle at build time (the browser loads Google Places
# with it), so it's public - restrict it to the app's address in Google Cloud.
ARG VITE_GOOGLE_PLACES_API_KEY=""
ENV VITE_GOOGLE_PLACES_API_KEY=$VITE_GOOGLE_PLACES_API_KEY
# Google Analytics 4 for the public pages (frontend/src/lib/analytics.ts).
# Empty means no analytics at all.
ARG VITE_GA_MEASUREMENT_ID=""
ENV VITE_GA_MEASUREMENT_ID=$VITE_GA_MEASUREMENT_ID
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/lease_pipeline ./lease_pipeline
COPY backend/scripts ./scripts
COPY --from=frontend /src/dist ./frontend
RUN useradd --system --uid 10001 app
USER app
ENV FRONTEND_DIST=/app/frontend
EXPOSE 8000
# One worker on purpose: assistant runs, the stale-run sweeper and the rate
# limiter live in the process. Caddy in front is the only proxy trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
