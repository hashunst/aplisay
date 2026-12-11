# syntax=docker/dockerfile:1
#
# Custom livekit/sip image: outbound SIP registration (livekit/sip PR #774).
#
# Why this exists:
#   The SIP provider (OpenSIPS 3.2) delivers inbound calls to a *registered*
#   contact — the softphone model (MicroSIP) — and stock livekit/sip cannot
#   send REGISTER (livekit/sip#524; the LiveKit community confirms trunks are
#   INVITE-only). Without a registration the provider never routes calls to
#   this node, so inbound phone calls never arrive.
#
#   This build carries livekit/sip PR #774 (skyzer/sip:outbound-register),
#   which adds a per-node `sip_registrations` section to the SIP config:
#   REGISTER with digest auth, rport (so the registrar answers the NAT-mapped
#   source), OPTIONS keepalive to hold the NAT binding open, 423 Interval
#   Too-Brief negotiation, and best-effort withdrawal on shutdown.
#
# Pinned to the PR head commit below. To pick up upstream fixes, bump
# SIP_PR_SHA (see https://github.com/livekit/sip/pull/774 for the head).
#
# Network notes for this host:
#   - Docker Hub is not directly reachable; base images come from a registry
#     mirror (override GO_IMAGE / DEBIAN_IMAGE with --build-arg).
#   - deb.debian.org is not reachable (fastly edge times out); apt is pointed
#     at ftp.debian.org (main) and security.debian.org (security) over
#     plain http — the https edge fails certificate verification on this
#     network. Package authenticity is still guaranteed: apt verifies the
#     GPG signature of every index against the debian-archive-keyring.
#     Order matters: the debian-security URL is rewritten first, then the
#     plain debian one.
ARG GO_IMAGE=docker.arvancloud.ir/library/golang:1.26
ARG DEBIAN_IMAGE=docker.arvancloud.ir/library/debian:trixie-slim

FROM ${GO_IMAGE} AS source
ARG SIP_PR_SHA=9813bf160d5cd84acdb933573c7c22713f24c183
# Point apt at reachable mirrors (handles both one-line and deb822 layouts).
RUN set -eux; \
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
        if [ -f "$f" ]; then \
            sed -i -e 's|http://deb.debian.org/debian-security|http://security.debian.org/debian-security|g' \
                   -e 's|http://deb.debian.org/debian|http://ftp.debian.org/debian|g' "$f"; \
        fi; \
    done; \
    apt-get update; \
    apt-get install -y --no-install-recommends git ca-certificates; \
    rm -rf /var/lib/apt/lists/*
# Fetch the pinned PR head from livekit/sip; fall back to the PR ref if a
# fetch-by-SHA is not allowed.
RUN git init /src \
    && cd /src \
    && git remote add origin https://github.com/livekit/sip.git \
    && (git fetch --depth 1 origin "${SIP_PR_SHA}" \
        || git fetch --depth 100 origin pull/774/head) \
    && git checkout --force FETCH_HEAD

FROM ${GO_IMAGE} AS builder
ARG TARGETPLATFORM
ARG VERSION=0.0.0-pr774
WORKDIR /workspace

# install libopus (same as upstream livekit/sip); apt via reachable mirrors
RUN set -eux; \
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
        if [ -f "$f" ]; then \
            sed -i -e 's|http://deb.debian.org/debian-security|http://security.debian.org/debian-security|g' \
                   -e 's|http://deb.debian.org/debian|http://ftp.debian.org/debian|g' "$f"; \
        fi; \
    done; \
    apt-get update; \
    apt-get install -y --no-install-recommends pkg-config libopus-dev libopusfile-dev libsoxr-dev

# download go modules.
# proxy.golang.org returns 403 for module zips from this network; goproxy.cn
# mirrors the whole proxy. Override with --build-arg GOPROXY=...
ARG GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
ENV GOPROXY=${GOPROXY}
COPY --from=source /src/go.mod .
COPY --from=source /src/go.sum .
RUN go mod download

# copy source
COPY --from=source /src/res/ res/
COPY --from=source /src/cmd/ cmd/
COPY --from=source /src/pkg/ pkg/
COPY --from=source /src/version/ version/

# build (same as upstream livekit/sip)
RUN if [ "$TARGETPLATFORM" = "linux/arm64" ]; then GOARCH=arm64; else GOARCH=amd64; fi && \
    CGO_ENABLED=1 GOOS=linux GOARCH=${GOARCH} GO111MODULE=on go build -a \
    -ldflags "-X github.com/livekit/sip/version.Version=${VERSION}" \
    -o livekit-sip ./cmd/livekit-sip

FROM ${DEBIAN_IMAGE}

# trixie-slim ships without ca-certificates, so apt cannot verify HTTPS.
# Borrow the bundle from the source stage (which fetched it over HTTPS).
COPY --from=source /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt

# install runtime libraries (same as upstream livekit/sip); apt via reachable mirrors
RUN set -eux; \
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
        if [ -f "$f" ]; then \
            sed -i -e 's|http://deb.debian.org/debian-security|http://security.debian.org/debian-security|g' \
                   -e 's|http://deb.debian.org/debian|http://ftp.debian.org/debian|g' "$f"; \
        fi; \
    done; \
    apt-get update; \
    apt-get install -y --no-install-recommends libopus0 libopusfile0 libsoxr0 ca-certificates; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

# copy binary
COPY --from=builder /workspace/livekit-sip /bin/

WORKDIR /sip

# run
ENTRYPOINT ["livekit-sip", "--config=/sip/config.yaml"]