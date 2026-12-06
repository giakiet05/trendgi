# Build context is the repository root: the admin web imports packages/ui (ADR-0046).
# Dockerfile.dockerignore keeps the context to apps/admin-web and packages/ui.
FROM node:22-bookworm-slim AS dependencies
WORKDIR /repo/apps/admin-web
COPY apps/admin-web/package.json apps/admin-web/package-lock.json ./
RUN npm ci --ignore-scripts --no-fund

FROM dependencies AS source
COPY packages/ui /repo/packages/ui
COPY apps/admin-web ./

FROM source AS test
CMD ["sh", "-c", "npm run typecheck && npm run lint && npm test"]

FROM source AS builder
RUN npm run build

FROM nginx:stable-alpine AS production
WORKDIR /app
COPY --from=builder /repo/apps/admin-web/dist /usr/share/nginx/html
COPY apps/admin-web/nginx.conf.template apps/admin-web/start.sh ./
RUN chmod 755 /app/start.sh
ENV APP_DATA_MODE=hybrid
ENV API_UPSTREAM=http://server:8080
USER nginx
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s CMD wget -qO- http://127.0.0.1:3000/healthz || exit 1
ENTRYPOINT ["/app/start.sh"]
