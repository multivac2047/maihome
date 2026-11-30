# Reverse proxy and website in one image: the portal SPA is built from Git in
# the first stage and served by nginx in the second. Build context: repo root.

FROM node:22.23.2-bookworm-slim@sha256:48e4b67d85f87bd551df43704e24d252f56cc5f8e9718841aace50f19948f0f9 AS web
WORKDIR /web
COPY portal/apps/web/package.json portal/apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY portal/apps/web/ ./
RUN npm run build

FROM nginx:1.28.0-alpine@sha256:30f1c0d78e0ad60901648be663a710bdadf19e4c10ac6782c235200619158284
COPY --from=web /web/dist /usr/share/nginx/portal
# Rendered at start by the image's envsubst step (only the variables listed
# in NGINX_ENVSUBST_FILTER are substituted, so nginx's own $vars survive).
COPY deploy/proxy/default.conf.template /etc/nginx/templates/default.conf.template
ENV NGINX_ENVSUBST_FILTER="^(PORTAL_HOSTNAMES|BOT_HOSTNAME)$"
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/healthz >/dev/null || exit 1
