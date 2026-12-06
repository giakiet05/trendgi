# Public site Trend Gì (ADR-0046). Build context is the repository root: the site imports packages/ui.
# Dockerfile.dockerignore keeps the context to apps/user-web and packages/ui.
FROM node:22-bookworm-slim AS dependencies
WORKDIR /repo/apps/user-web
COPY apps/user-web/package.json apps/user-web/package-lock.json ./
RUN npm ci --ignore-scripts --no-fund

FROM dependencies AS source
COPY packages/ui /repo/packages/ui
COPY apps/user-web ./

FROM source AS test
CMD ["npm", "test"]

FROM source AS builder
RUN npm run build

FROM node:22-bookworm-slim AS production
WORKDIR /app
# Runtime executes `node` directly; strip unused package managers (and their npm CVEs) from the production image.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx /usr/local/lib/node_modules/corepack /usr/local/bin/corepack /opt/yarn*
ENV NODE_ENV=production HOST=0.0.0.0 PORT=4321
COPY --from=builder /repo/apps/user-web/package.json ./
COPY --from=builder /repo/apps/user-web/node_modules ./node_modules
COPY --from=builder /repo/apps/user-web/dist ./dist
USER node
EXPOSE 4321
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s CMD ["node", "-e", "fetch('http://127.0.0.1:' + (process.env.PORT || 4321) + '/robots.txt').then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
CMD ["node", "./dist/server/entry.mjs"]
