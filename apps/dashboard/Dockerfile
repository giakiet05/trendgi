FROM node:22-bookworm-slim AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-fund

FROM dependencies AS test
COPY . .
CMD ["sh", "-c", "npm run typecheck && npm run lint && npm test"]

FROM dependencies AS builder
COPY . .
RUN npm run build

FROM nginx:stable-alpine AS production
WORKDIR /app
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf.template start.sh ./
RUN chmod 755 /app/start.sh
ENV APP_DATA_MODE=hybrid
ENV API_UPSTREAM=http://server:8080
USER nginx
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s CMD wget -qO- http://127.0.0.1:3000/healthz || exit 1
ENTRYPOINT ["/app/start.sh"]
