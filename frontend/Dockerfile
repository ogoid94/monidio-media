# syntax=docker/dockerfile:1
# NOTE: Standalone development/preview Dockerfile only.
# Production deployment packages the built SPA static assets directly into the FastAPI
# backend container (/app/static) via the multi-stage backend/Dockerfile per ARCHITECTURE §2.
# docker-compose.yml orchestrates exactly 5 services (db, migrate, app, worker, backup).

FROM node:24-bookworm-slim AS build

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . ./
RUN npm run build

FROM nginx:alpine AS runtime
COPY --from=build /app/build /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
