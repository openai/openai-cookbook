FROM node:26-slim AS build
WORKDIR /app
COPY package*.json tsconfig*.json ./
RUN npm ci --ignore-scripts
COPY src ./src
COPY scripts ./scripts
RUN npm run build

FROM node:26-slim
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app/dist ./dist
COPY package.json ./
COPY src/server.ts src/session.ts ./src/
USER node
EXPOSE 5173
CMD ["node", "src/server.ts"]
