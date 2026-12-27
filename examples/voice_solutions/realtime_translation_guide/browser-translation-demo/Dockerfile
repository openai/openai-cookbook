ARG NODE_VERSION=26
FROM node:${NODE_VERSION}-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY vite.config.ts ./
COPY src ./src
RUN npm run build && npm prune --omit=dev --ignore-scripts

FROM node:${NODE_VERSION}-slim
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY --chown=node:node package.json ./
COPY --chown=node:node src/server.ts src/session.ts ./src/
COPY --chown=node:node src/public/languages.ts ./src/public/

USER node
EXPOSE 5173
CMD ["node", "--experimental-strip-types", "src/server.ts"]
