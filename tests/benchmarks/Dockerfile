FROM node:22.23.4-slim AS base

FROM base AS installed
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    ca-certificates curl git jq procps unzip xz-utils zstd && rm -rf /var/lib/apt/lists/* \
    && mkdir /work && chown node /work
ENV HOME=/home/node PATH=/home/node/.local/bin:$PATH TERM=xterm-256color
USER node
WORKDIR /work
RUN curl -fsSL https://pi.dev/install.sh -o /tmp/pi.sh && sh /tmp/pi.sh && pi --version
COPY --chown=node:node . /tmp/src/
RUN sh /tmp/src/install.sh && a0lite info

FROM installed AS idle
RUN curl -fsSL https://chatgpt.com/codex/install.sh -o /tmp/codex.sh \
    && CODEX_NON_INTERACTIVE=1 sh /tmp/codex.sh --release 0.177.3 && codex --version
RUN curl -fsSL https://claude.ai/install.sh -o /tmp/claude.sh && bash /tmp/claude.sh 2.1.346 && claude --version

FROM base AS codex-package
RUN npm install -g @openai/codex@0.178.0 --no-audit --no-fund

FROM base AS pi-package
RUN npm install -g @earendil-works/pi-coding-agent@1.10.0 --no-audit --no-fund

FROM python:3.12.16-slim AS tasks
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    git make sqlite3 procps curl zip unzip ripgrep iproute2 jq file netcat-openbsd tzdata libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 -m -d /lab -s /bin/bash worker && mkdir /work && chown worker /work
COPY --from=base /usr/local/bin/node /usr/local/bin/
RUN printf '#!/bin/sh\nexec python3 /opt/a0lite/__main__.py "$@"\n' > /usr/local/bin/a0lite \
    && chmod +x /usr/local/bin/a0lite
COPY a0lite /opt/a0lite
RUN chmod -R a+rX /opt/a0lite
ENV HOME=/lab A0LITE_HOME=/lab/home PI_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
USER worker
RUN a0lite info

FROM tasks AS codex
COPY --from=codex-package /usr/local/lib/node_modules/@openai /opt/openai
USER root
RUN ln -s /opt/openai/codex/bin/codex.js /usr/local/bin/codex
USER worker
RUN codex --version

FROM tasks AS claude
USER root
RUN base=https://downloads.claude.ai/claude-code-releases/2.1.352 \
    && curl -fsSL "$base/linux-x64/claude" -o /usr/local/bin/claude \
    && curl -fsSL "$base/manifest.json" | jq -r '.platforms["linux-x64"].checksum + "  /usr/local/bin/claude"' | sha256sum -c - \
    && chmod +x /usr/local/bin/claude
ENV DISABLE_AUTOUPDATER=1
USER worker
RUN claude --version

FROM tasks AS pi
COPY --from=pi-package /usr/local/lib/node_modules/@earendil-works/pi-coding-agent /opt/pi
COPY tests/benchmarks/venice.ts /opt/venice.ts
USER root
RUN ln -s /opt/pi/dist/bundle/cli.js /usr/local/bin/pi
USER worker
RUN pi --version
