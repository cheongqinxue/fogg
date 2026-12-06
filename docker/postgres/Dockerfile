# Preserve PostGIS and add pgvector for account-scoped embedding search.
FROM postgis/postgis:16-3.4-alpine

ARG PGVECTOR_VERSION=0.8.1
ARG PGMQ_VERSION=1.5.1

RUN apk add --no-cache --virtual .pgvector-build-deps build-base clang15 llvm15-dev git \
    && git clone --depth 1 --branch "v${PGVECTOR_VERSION}" \
        https://github.com/pgvector/pgvector.git /tmp/pgvector \
    && make -C /tmp/pgvector \
    && make -C /tmp/pgvector install \
    && git clone --depth 1 --branch "v${PGMQ_VERSION}" https://github.com/pgmq/pgmq.git /tmp/pgmq \
    && make -C /tmp/pgmq/pgmq-extension install \
    && rm -rf /tmp/pgmq \
    && rm -rf /tmp/pgvector \
    && apk del .pgvector-build-deps
