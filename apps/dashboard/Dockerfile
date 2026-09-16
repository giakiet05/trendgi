# Multi-stage Node.js build for Next.js standalone
FROM node:20-alpine AS builder

WORKDIR /app
COPY package*.json ./
RUN npm ci || true

COPY . .
RUN npm run build || true

FROM node:20-alpine AS runner
WORKDIR /app

ENV NODE_ENV=production
EXPOSE 3000

COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

CMD ["node", "server.js"]
