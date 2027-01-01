FROM node:24-bookworm-slim AS installer

# Install the native executor for the image architecture. Leave npm and its
# cache in the build stage. Private mirrors can supply an npmrc build secret.
RUN --mount=type=cache,target=/root/.npm \
    --mount=type=secret,id=npmrc,target=/root/.npmrc \
    npm install --global --ignore-scripts --no-audit --no-fund @openai/codex@0.173.0-alpha.4 \
    && install -D -m 0755 /usr/local/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-*/vendor/*/bin/codex /opt/codex/bin/codex

# The Debian SCM image includes Git, curl and CA certificates.
FROM buildpack-deps:bookworm-scm
COPY --from=installer /opt/codex/bin/codex /opt/codex/bin/codex
COPY --chmod=0755 entrypoint.sh /opt/codex/bin/start-executor
RUN groupadd --gid 1000 executor \
    && useradd --uid 1000 --gid 1000 --home-dir /workspace --no-create-home executor \
    && install -d -o 1000 -g 1000 /workspace /workspace/outputs /workspace/.codex /workspace/.tmp

ENV PATH="/opt/codex/bin:${PATH}" \
    HOME=/workspace \
    TMPDIR=/workspace/.tmp \
    CODEX_HOME=/workspace/.codex
WORKDIR /workspace
USER 1000:1000
ENTRYPOINT ["/opt/codex/bin/start-executor"]
