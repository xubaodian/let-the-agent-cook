FROM node:24-bookworm-slim AS web
WORKDIR /work
COPY package.json ./
RUN ELECTRON_SKIP_BINARY_DOWNLOAD=1 npm install --no-audit --no-fund
COPY index.html tsconfig.json vite.config.ts ./
COPY src/ src/
RUN npm run build

FROM caddy:2-alpine
COPY --from=web /work/dist/ /srv/
