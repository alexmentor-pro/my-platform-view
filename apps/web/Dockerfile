# Production web image: the built SPA inside Caddy, which also terminates HTTPS
# and proxies /api to the API (infra/Caddyfile, mounted at run time).
# Built in GitHub Actions: the Vite build needs 1–1.5 GB of RAM (README §3.1а).

FROM node:24-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2.10-alpine
COPY --from=build /web/dist /srv
